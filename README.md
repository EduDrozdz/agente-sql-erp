# Agente SQL para ERP

Agente de IA que responde perguntas em português sobre o banco de dados de um ERP.
Ele descobre as tabelas sozinho, escreve o SQL, executa, confere o resultado e explica a resposta.

```
> Quais módulos têm mais chamados críticos abertos?
  ↳ listar_tabelas
  ↳ descrever_tabela chamados
  ↳ SQL: SELECT modulo, COUNT(*) FROM chamados WHERE prioridade = 'critica' AND status != 'resolvido' GROUP BY modulo ORDER BY 2 DESC
```

> Os dados são **fictícios**, gerados com a biblioteca Faker. Nenhum dado real de empresa é usado.

## Como funciona

```
pergunta ──► Claude ──► pede uma ferramenta ──► Python executa no SQLite ──┐
                ▲                                                         │
                └──────────────── resultado da ferramenta ◄───────────────┘
             (repete até ter a resposta, no máximo 15 rodadas)
```

O loop do agente é escrito à mão em [`agente/agente.py`](agente/agente.py), sem framework, usando o SDK oficial da Anthropic.
O modelo tem três ferramentas ([`agente/ferramentas.py`](agente/ferramentas.py)):

| Ferramenta | O que faz |
|---|---|
| `listar_tabelas` | Lista as tabelas e quantas linhas cada uma tem |
| `descrever_tabela` | Colunas, tipos, chaves estrangeiras e linhas de exemplo |
| `executar_consulta` | Roda um `SELECT` e devolve até 50 linhas |

### Segurança: a IA só consegue ler

1. O banco é aberto em **modo somente leitura** (`mode=ro`).
2. Um **authorizer do SQLite** nega qualquer operação que não seja leitura (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `PRAGMA`, `ATTACH`...), mesmo escondida dentro de um `WITH`.
3. Uma instrução por vez, **limite de 50 linhas** e **5 segundos** por consulta.

Erros de SQL voltam para o modelo como `is_error`, e ele corrige a consulta sozinho.

## Banco de dados

Gerado por [`criar_banco.py`](criar_banco.py), com semente fixa (sempre os mesmos dados):

| Tabela | Linhas | Conteúdo |
|---|---|---|
| `clientes` | 120 | PJ/PF, cidade, UF, segmento |
| `vendedores` | 8 | nome e região |
| `produtos` | 14 | licenças, serviços, hardware e suporte |
| `pedidos` | 900 | jan/2025 a dez/2026, status aberto/faturado/cancelado |
| `itens_pedido` | ~2.250 | produto, quantidade e preço praticado |
| `chamados` | 400 | módulo do ERP, prioridade, status, responsável, datas |

## Como rodar

Precisa de Python 3.10+ e de uma conta no [Claude Console](https://platform.claude.com) (a API é paga por uso).

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

python criar_banco.py
python main.py
```

Pergunta única: `python main.py "Qual vendedor faturou mais em 2026?"`
Mais raciocínio em perguntas difíceis: `python main.py --esforco high`

## Testes

Os testes rodam **sem chamar a API**. Eles verificam as travas de segurança e o loop do agente com um cliente falso:

```bash
python -m unittest -v
```

## Tecnologias

Python · SQLite · [Anthropic SDK](https://github.com/anthropics/anthropic-sdk-python) (Claude Opus 5.6, tool use) · Faker

## Próximos passos

- [ ] Conjunto de perguntas com resposta esperada para medir a taxa de acerto
- [ ] Interface web com Streamlit
- [ ] Versão com PostgreSQL
