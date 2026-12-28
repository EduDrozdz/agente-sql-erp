"""Ferramentas que o agente pode chamar para consultar o banco do ERP.

Segurança em três camadas, para a IA nunca alterar dados:
1. A conexão das consultas abre o arquivo em modo somente leitura (mode=ro).
2. Um "authorizer" do SQLite recusa qualquer operação que não seja leitura
   (INSERT, UPDATE, DELETE, DROP, PRAGMA, ATTACH...), mesmo escondida num CTE.
3. Cada consulta tem limite de linhas devolvidas e de tempo de execução.
"""

import json
import sqlite3
import time
from pathlib import Path

LIMITE_LINHAS = 50          # linhas devolvidas ao modelo por consulta
LIMITE_SEGUNDOS = 5.0       # tempo máximo de uma consulta
LINHAS_EXEMPLO = 3          # linhas de exemplo em descrever_tabela

# Operações que o authorizer libera; todo o resto é negado.
_PERMITIDAS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),  # WITH RECURSIVE
}


class ErroFerramenta(Exception):
    """Erro que vira um tool_result com is_error=True para o modelo."""


def _autorizador(acao, *_):
    return sqlite3.SQLITE_OK if acao in _PERMITIDAS else sqlite3.SQLITE_DENY


class BancoERP:
    def __init__(self, caminho: Path):
        caminho = Path(caminho).resolve()
        if not caminho.exists():
            raise FileNotFoundError(f"Banco não encontrado: {caminho}. Rode: python criar_banco.py")
        self.caminho = caminho
        # Conexão interna (confiável) para ler o esquema.
        self._meta = sqlite3.connect(f"{caminho.as_uri()}?mode=ro", uri=True)
        # Conexão das consultas geradas pela IA, com todas as travas.
        self._consultas = sqlite3.connect(f"{caminho.as_uri()}?mode=ro", uri=True)
        self._consultas.set_authorizer(_autorizador)

    # ---------- ferramentas ----------

    def listar_tabelas(self) -> dict:
        linhas = self._meta.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tabelas = []
        for (nome,) in linhas:
            total = self._meta.execute(f'SELECT COUNT(*) FROM "{nome}"').fetchone()[0]
            tabelas.append({"tabela": nome, "linhas": total})
        return {"tabelas": tabelas}

    def descrever_tabela(self, tabela: str) -> dict:
        existentes = {t["tabela"] for t in self.listar_tabelas()["tabelas"]}
        if tabela not in existentes:
            raise ErroFerramenta(f"Tabela '{tabela}' não existe. Tabelas: {', '.join(sorted(existentes))}")

        colunas = [
            {"coluna": c[1], "tipo": c[2], "obrigatoria": bool(c[3]), "chave_primaria": bool(c[5])}
            for c in self._meta.execute(f'PRAGMA table_info("{tabela}")')
        ]
        chaves = [
            {"coluna": f[3], "referencia": f"{f[2]}.{f[4]}"}
            for f in self._meta.execute(f'PRAGMA foreign_key_list("{tabela}")')
        ]
        sql_criacao = self._meta.execute(
            "SELECT sql FROM sqlite_master WHERE name = ?", (tabela,)
        ).fetchone()[0]
        cur = self._meta.execute(f'SELECT * FROM "{tabela}" LIMIT {LINHAS_EXEMPLO}')
        nomes = [d[0] for d in cur.description]
        exemplos = [dict(zip(nomes, linha)) for linha in cur.fetchall()]
        return {
            "tabela": tabela,
            "colunas": colunas,
            "chaves_estrangeiras": chaves,
            "create_table": sql_criacao,  # inclui os comentários com valores possíveis
            "exemplos": exemplos,
        }

    def executar_consulta(self, sql: str) -> dict:
        sql = sql.strip().rstrip(";").strip()
        if not sql:
            raise ErroFerramenta("Consulta vazia.")

        inicio = time.monotonic()
        self._consultas.set_progress_handler(
            lambda: 1 if time.monotonic() - inicio > LIMITE_SEGUNDOS else 0, 10_000
        )
        try:
            cur = self._consultas.execute(sql)
            if cur.description is None:
                raise ErroFerramenta("Só são permitidas consultas de leitura (SELECT / WITH).")
            nomes = [d[0] for d in cur.description]
            linhas = cur.fetchmany(LIMITE_LINHAS + 1)
        except sqlite3.DatabaseError as e:
            msg = str(e)
            if "not authorized" in msg:
                msg = "Operação bloqueada: este agente só pode LER dados (SELECT)."
            elif "interrupted" in msg:
                msg = f"Consulta passou de {LIMITE_SEGUNDOS:.0f}s e foi interrompida. Simplifique ou agregue."
            raise ErroFerramenta(f"Erro no SQL: {msg}") from None
        except sqlite3.ProgrammingError as e:
            raise ErroFerramenta(f"Erro no SQL: {e}") from None
        finally:
            self._consultas.set_progress_handler(None, 0)

        truncado = len(linhas) > LIMITE_LINHAS
        linhas = linhas[:LIMITE_LINHAS]
        return {
            "colunas": nomes,
            "linhas": [list(l) for l in linhas],
            "total_devolvido": len(linhas),
            "truncado": truncado,
            "aviso": f"Resultado cortado em {LIMITE_LINHAS} linhas; use agregação ou LIMIT." if truncado else None,
        }

    # ---------- despacho ----------

    def executar(self, nome: str, entrada: dict) -> str:
        """Roda a ferramenta pedida pelo modelo e devolve o resultado em JSON."""
        if nome == "listar_tabelas":
            resultado = self.listar_tabelas()
        elif nome == "descrever_tabela":
            resultado = self.descrever_tabela(entrada["tabela"])
        elif nome == "executar_consulta":
            resultado = self.executar_consulta(entrada["sql"])
        else:
            raise ErroFerramenta(f"Ferramenta desconhecida: {nome}")
        return json.dumps(resultado, ensure_ascii=False, default=str)


# Definições enviadas para a API (JSON Schema). strict=True garante argumentos válidos.
DEFINICOES = [
    {
        "name": "listar_tabelas",
        "description": "Lista as tabelas do banco do ERP e quantas linhas cada uma tem. "
                       "Use no começo para saber o que existe.",
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "descrever_tabela",
        "description": "Mostra as colunas, tipos, chaves estrangeiras, o CREATE TABLE (com comentários "
                       "sobre valores possíveis) e algumas linhas de exemplo de uma tabela. "
                       "Use antes de escrever SQL sobre uma tabela que você ainda não viu.",
        "input_schema": {
            "type": "object",
            "properties": {"tabela": {"type": "string", "description": "Nome exato da tabela."}},
            "required": ["tabela"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "executar_consulta",
        "description": f"Executa UMA consulta SQL de leitura (SELECT ou WITH) no SQLite e devolve até "
                       f"{LIMITE_LINHAS} linhas. Escritas são bloqueadas. Prefira agregações "
                       f"(COUNT, SUM, GROUP BY) a trazer muitas linhas.",
        "input_schema": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "A consulta SQL, dialeto SQLite."}},
            "required": ["sql"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]
