"""Gera um banco SQLite com dados fictícios de um ERP (clientes, vendas e chamados).

Uso:
    python criar_banco.py            # cria data/erp.db
    python criar_banco.py --seed 7   # outra combinação de dados

Os dados são inventados pela biblioteca Faker; nenhum dado real é usado.
A semente fixa faz o banco sair sempre igual, o que permite comparar
as respostas do agente com respostas esperadas.
"""

import argparse
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from faker import Faker

CAMINHO_BANCO = Path(__file__).parent / "data" / "erp.db"

# Data de referência do banco: "hoje", para o agente e para os dados gerados.
DATA_REFERENCIA = date(2026, 12, 20)

ESQUEMA = """
CREATE TABLE clientes (
    id             INTEGER PRIMARY KEY,
    nome           TEXT NOT NULL,
    documento      TEXT NOT NULL,          -- CNPJ ou CPF
    tipo_pessoa    TEXT NOT NULL CHECK (tipo_pessoa IN ('PJ', 'PF')),
    cidade         TEXT NOT NULL,
    uf             TEXT NOT NULL,
    segmento       TEXT NOT NULL,
    data_cadastro  TEXT NOT NULL           -- AAAA-MM-DD
);

CREATE TABLE vendedores (
    id      INTEGER PRIMARY KEY,
    nome    TEXT NOT NULL,
    regiao  TEXT NOT NULL
);

CREATE TABLE produtos (
    id         INTEGER PRIMARY KEY,
    nome       TEXT NOT NULL,
    categoria  TEXT NOT NULL,
    preco      REAL NOT NULL,              -- preço de tabela em R$
    estoque    INTEGER NOT NULL
);

CREATE TABLE pedidos (
    id           INTEGER PRIMARY KEY,
    cliente_id   INTEGER NOT NULL REFERENCES clientes(id),
    vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
    data_pedido  TEXT NOT NULL,            -- AAAA-MM-DD
    status       TEXT NOT NULL CHECK (status IN ('aberto', 'faturado', 'cancelado')),
    valor_total  REAL NOT NULL             -- soma dos itens em R$
);

CREATE TABLE itens_pedido (
    id              INTEGER PRIMARY KEY,
    pedido_id       INTEGER NOT NULL REFERENCES pedidos(id),
    produto_id      INTEGER NOT NULL REFERENCES produtos(id),
    quantidade      INTEGER NOT NULL,
    preco_unitario  REAL NOT NULL
);

CREATE TABLE chamados (
    id               INTEGER PRIMARY KEY,
    cliente_id       INTEGER NOT NULL REFERENCES clientes(id),
    titulo           TEXT NOT NULL,
    modulo           TEXT NOT NULL,        -- módulo do ERP afetado
    prioridade       TEXT NOT NULL CHECK (prioridade IN ('baixa', 'media', 'alta', 'critica')),
    status           TEXT NOT NULL CHECK (status IN ('aberto', 'em_andamento', 'resolvido')),
    responsavel      TEXT NOT NULL,
    data_abertura    TEXT NOT NULL,        -- AAAA-MM-DD
    data_fechamento  TEXT                  -- NULL enquanto não resolvido
);
"""

SEGMENTOS = ["Indústria", "Varejo", "Distribuição", "Serviços", "Agronegócio", "Construção"]
REGIOES = ["Sul", "Sudeste", "Centro-Oeste", "Nordeste", "Norte"]
UFS = ["PR", "PR", "PR", "SC", "RS", "SP", "SP", "MG", "RJ", "GO", "BA", "PE"]

PRODUTOS = {
    "Licenças": [("Licença ERP - usuário", 189.90), ("Licença CRM - usuário", 129.90),
                 ("Licença BI - usuário", 99.90), ("Licença WMS - usuário", 149.90)],
    "Serviços": [("Hora de consultoria", 220.00), ("Implantação módulo fiscal", 4800.00),
                 ("Treinamento in company", 2500.00), ("Migração de dados", 3900.00)],
    "Hardware": [("Coletor de dados", 2890.00), ("Impressora de etiquetas", 1650.00),
                 ("Leitor de código de barras", 420.00), ("Terminal de ponto", 1980.00)],
    "Suporte": [("Plano de suporte mensal", 690.00), ("Plano de suporte premium", 1490.00)],
}

MODULOS = ["Financeiro", "Estoque", "Vendas", "Fiscal", "Compras", "Integração", "CRM"]
TITULOS = {
    "Financeiro": ["Boleto gerado com vencimento errado", "Conciliação bancária não fecha",
                   "Erro ao baixar título a receber"],
    "Estoque": ["Saldo de estoque negativo", "Inventário não atualiza o saldo",
                "Lote não aparece na separação"],
    "Vendas": ["Pedido não libera para faturamento", "Desconto aplicado em dobro",
               "Tabela de preço não carrega"],
    "Fiscal": ["Rejeição na emissão da NF-e", "CFOP incorreto na nota", "Erro no cálculo do ICMS-ST"],
    "Compras": ["Cotação não envia e-mail ao fornecedor", "Pedido de compra duplicado"],
    "Integração": ["Integração com e-commerce parou", "API retorna erro 500 ao enviar pedido",
                   "Robô RPA falhou na importação de notas"],
    "CRM": ["Oportunidade some do funil", "Relatório de visitas em branco"],
}
RESPONSAVEIS = ["Ana Souza", "Bruno Lima", "Carla Mendes", "Diego Rocha"]


def data_aleatoria(rng: random.Random, inicio: date, fim: date) -> date:
    return inicio + timedelta(days=rng.randint(0, (fim - inicio).days))


def criar_banco(caminho: Path = CAMINHO_BANCO, seed: int = 42) -> Path:
    rng = random.Random(seed)
    fake = Faker("pt_BR")
    fake.seed_instance(seed)

    caminho.parent.mkdir(parents=True, exist_ok=True)
    if caminho.exists():
        caminho.unlink()

    con = sqlite3.connect(caminho)
    con.executescript(ESQUEMA)

    # Clientes
    clientes = []
    for i in range(1, 121):
        pj = rng.random() < 0.8
        clientes.append((
            i,
            fake.company() if pj else fake.name(),
            fake.cnpj() if pj else fake.cpf(),
            "PJ" if pj else "PF",
            fake.city(),
            rng.choice(UFS),
            rng.choice(SEGMENTOS),
            data_aleatoria(rng, date(2022, 1, 1), date(2026, 6, 30)).isoformat(),
        ))
    con.executemany("INSERT INTO clientes VALUES (?,?,?,?,?,?,?,?)", clientes)

    # Vendedores
    vendedores = [(i, fake.name(), rng.choice(REGIOES)) for i in range(1, 9)]
    con.executemany("INSERT INTO vendedores VALUES (?,?,?)", vendedores)

    # Produtos
    produtos = []
    pid = 1
    for categoria, itens in PRODUTOS.items():
        for nome, preco in itens:
            produtos.append((pid, nome, categoria, preco, rng.randint(0, 300)))
            pid += 1
    con.executemany("INSERT INTO produtos VALUES (?,?,?,?,?)", produtos)

    # Pedidos e itens (jan/2025 até a data de referência)
    item_id = 1
    for pedido_id in range(1, 901):
        data_pedido = data_aleatoria(rng, date(2025, 1, 1), DATA_REFERENCIA)
        recente = (DATA_REFERENCIA - data_pedido).days < 20
        status = rng.choices(
            ["aberto", "faturado", "cancelado"],
            weights=[60, 35, 5] if recente else [3, 89, 8],
        )[0]
        itens = []
        for produto in rng.sample(produtos, rng.randint(1, 4)):
            quantidade = rng.randint(1, 20) if produto[2] == "Licenças" else rng.randint(1, 5)
            # pequena variação de preço (descontos)
            preco_unitario = round(produto[3] * rng.uniform(0.85, 1.0), 2)
            itens.append((item_id, pedido_id, produto[0], quantidade, preco_unitario))
            item_id += 1
        valor_total = round(sum(q * p for _, _, _, q, p in itens), 2)
        con.execute(
            "INSERT INTO pedidos VALUES (?,?,?,?,?,?)",
            (pedido_id, rng.randint(1, len(clientes)), rng.randint(1, len(vendedores)),
             data_pedido.isoformat(), status, valor_total),
        )
        con.executemany("INSERT INTO itens_pedido VALUES (?,?,?,?,?)", itens)

    # Chamados (jun/2025 até a data de referência)
    for chamado_id in range(1, 401):
        modulo = rng.choice(MODULOS)
        abertura = data_aleatoria(rng, date(2025, 6, 1), DATA_REFERENCIA)
        idade = (DATA_REFERENCIA - abertura).days
        if idade > 30:
            status = rng.choices(["resolvido", "aberto", "em_andamento"], weights=[92, 4, 4])[0]
        else:
            status = rng.choices(["resolvido", "aberto", "em_andamento"], weights=[40, 35, 25])[0]
        fechamento = None
        if status == "resolvido":
            fechamento = min(abertura + timedelta(days=rng.randint(0, 15)), DATA_REFERENCIA).isoformat()
        con.execute(
            "INSERT INTO chamados VALUES (?,?,?,?,?,?,?,?,?)",
            (chamado_id, rng.randint(1, len(clientes)), rng.choice(TITULOS[modulo]), modulo,
             rng.choices(["baixa", "media", "alta", "critica"], weights=[30, 40, 22, 8])[0],
             status, rng.choice(RESPONSAVEIS), abertura.isoformat(), fechamento),
        )

    con.commit()
    con.close()
    return caminho


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42, help="semente dos dados (padrão: 42)")
    args = parser.parse_args()
    caminho = criar_banco(seed=args.seed)
    print(f"Banco criado em {caminho}")
