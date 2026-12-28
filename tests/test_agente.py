"""Testes que rodam sem chamar a API: travas de segurança e o loop do agente.

Uso:
    python -m unittest -v
"""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from agente import AgenteSQL, BancoERP
from agente.ferramentas import LIMITE_LINHAS, ErroFerramenta
from criar_banco import criar_banco


class TesteFerramentas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.caminho = criar_banco(Path(cls.tmp.name) / "erp.db")
        cls.banco = BancoERP(cls.caminho)

    @classmethod
    def tearDownClass(cls):
        cls.banco._meta.close()
        cls.banco._consultas.close()
        cls.tmp.cleanup()

    def test_lista_tabelas(self):
        nomes = {t["tabela"] for t in self.banco.listar_tabelas()["tabelas"]}
        self.assertEqual(nomes, {"clientes", "vendedores", "produtos", "pedidos", "itens_pedido", "chamados"})

    def test_descreve_tabela(self):
        d = self.banco.descrever_tabela("pedidos")
        self.assertIn("valor_total", [c["coluna"] for c in d["colunas"]])
        self.assertIn({"coluna": "cliente_id", "referencia": "clientes.id"}, d["chaves_estrangeiras"])

    def test_tabela_inexistente(self):
        with self.assertRaises(ErroFerramenta):
            self.banco.descrever_tabela("usuarios")

    def test_select_funciona(self):
        r = self.banco.executar_consulta("SELECT status, COUNT(*) FROM chamados GROUP BY status")
        self.assertEqual(r["colunas"], ["status", "COUNT(*)"])
        self.assertEqual(sum(l[1] for l in r["linhas"]), 400)

    def test_cte_funciona(self):
        r = self.banco.executar_consulta("WITH t AS (SELECT 1 AS x) SELECT x FROM t")
        self.assertEqual(r["linhas"], [[1]])

    def test_bloqueia_escrita(self):
        for sql in [
            "DELETE FROM clientes",
            "UPDATE produtos SET preco = 0",
            "INSERT INTO vendedores VALUES (99, 'x', 'Sul')",
            "DROP TABLE pedidos",
            "PRAGMA writable_schema = 1",
            "ATTACH DATABASE 'outro.db' AS o",
            "CREATE TABLE x (a)",
        ]:
            with self.subTest(sql=sql), self.assertRaises(ErroFerramenta):
                self.banco.executar_consulta(sql)
        # Nada mudou.
        con = sqlite3.connect(self.caminho)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 120)
        con.close()

    def test_bloqueia_varias_instrucoes(self):
        with self.assertRaises(ErroFerramenta):
            self.banco.executar_consulta("SELECT 1; DELETE FROM clientes")

    def test_limita_linhas(self):
        r = self.banco.executar_consulta("SELECT * FROM itens_pedido")
        self.assertEqual(r["total_devolvido"], LIMITE_LINHAS)
        self.assertTrue(r["truncado"])

    def test_sql_invalido_vira_erro(self):
        with self.assertRaises(ErroFerramenta):
            self.banco.executar_consulta("SELECT coluna_que_nao_existe FROM clientes")


class ClienteFalso:
    """Imita client.beta.messages.create devolvendo respostas prontas, em ordem."""

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.chamadas.append(kwargs)
        return self.respostas.pop(0)


def _resposta(stop_reason, *blocos):
    uso = NS(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    return NS(stop_reason=stop_reason, content=list(blocos), usage=uso)


class TesteLoop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.banco = BancoERP(criar_banco(Path(self.tmp.name) / "erp.db"))

    def tearDown(self):
        self.banco._meta.close()
        self.banco._consultas.close()
        self.tmp.cleanup()

    def test_executa_ferramenta_e_responde(self):
        cliente = ClienteFalso([
            _resposta("tool_use", NS(type="tool_use", id="t1", name="executar_consulta",
                                     input={"sql": "SELECT COUNT(*) FROM clientes"})),
            _resposta("end_turn", NS(type="text", text="Há 120 clientes.")),
        ])
        agente = AgenteSQL(banco=self.banco, data_referencia="2026-12-20", client=cliente)

        self.assertEqual(agente.perguntar("Quantos clientes?"), "Há 120 clientes.")
        # A segunda chamada leva o resultado da ferramenta de volta para o modelo.
        resultado = cliente.chamadas[1]["messages"][2]["content"][0]
        self.assertEqual(resultado["tool_use_id"], "t1")
        self.assertEqual(json.loads(resultado["content"])["linhas"], [[120]])
        self.assertEqual(agente.uso_total["entrada"], 20)

    def test_erro_de_sql_volta_como_is_error(self):
        cliente = ClienteFalso([
            _resposta("tool_use", NS(type="tool_use", id="t1", name="executar_consulta",
                                     input={"sql": "DELETE FROM clientes"})),
            _resposta("end_turn", NS(type="text", text="Não posso apagar dados.")),
        ])
        agente = AgenteSQL(banco=self.banco, data_referencia="2026-12-20", client=cliente)
        agente.perguntar("Apague os clientes")
        resultado = cliente.chamadas[1]["messages"][2]["content"][0]
        self.assertTrue(resultado["is_error"])

    def test_recusa(self):
        cliente = ClienteFalso([_resposta("refusal")])
        agente = AgenteSQL(banco=self.banco, data_referencia="2026-12-20", client=cliente)
        self.assertIn("recusou", agente.perguntar("..."))


if __name__ == "__main__":
    unittest.main()
