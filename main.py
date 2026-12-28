"""Converse com o agente pelo terminal.

Uso:
    python main.py
    python main.py --esforco high
    python main.py "Quantos chamados críticos estão abertos?"   # pergunta única
"""

import argparse
import sys

import anthropic

from agente import AgenteSQL, BancoERP, Evento
from criar_banco import CAMINHO_BANCO, DATA_REFERENCIA, criar_banco

CINZA, AZUL, VERMELHO, RESET = "\033[90m", "\033[94m", "\033[91m", "\033[0m"


def mostrar_evento(e: Evento) -> None:
    if e.tipo == "ferramenta":
        if e.nome == "executar_consulta":
            print(f"{AZUL}  ↳ SQL:{RESET} {CINZA}{' '.join(e.detalhe.split())}{RESET}")
        else:
            print(f"{AZUL}  ↳ {e.nome}{RESET} {CINZA}{e.detalhe}{RESET}")
    elif e.tipo == "erro_ferramenta":
        print(f"{VERMELHO}  ↳ erro: {e.detalhe}{RESET}")


def responder(agente: AgenteSQL, pergunta: str) -> None:
    try:
        print(f"\n{agente.perguntar(pergunta)}\n")
    except anthropic.AuthenticationError:
        sys.exit("Sem credencial válida. Rode `ant auth login` ou defina ANTHROPIC_API_KEY.")
    except anthropic.PermissionDeniedError as e:
        sys.exit(f"Sem permissão para usar a API: {e.message}")
    except anthropic.RateLimitError:
        print("Limite de requisições atingido. Espere um pouco e tente de novo.")
    except anthropic.BadRequestError as e:
        print(f"Requisição recusada pela API: {e.message}")
    except anthropic.APIStatusError as e:
        print(f"Erro da API ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        print("Sem conexão com a API. Confira a internet.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Agente que responde perguntas sobre o banco do ERP.")
    parser.add_argument("pergunta", nargs="?", help="faz uma pergunta só e sai")
    parser.add_argument("--esforco", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    args = parser.parse_args()

    if not CAMINHO_BANCO.exists():
        criar_banco()

    agente = AgenteSQL(
        banco=BancoERP(CAMINHO_BANCO),
        data_referencia=DATA_REFERENCIA.isoformat(),
        esforco=args.esforco,
        ao_evento=mostrar_evento,
    )

    if args.pergunta:
        responder(agente, args.pergunta)
        return

    print("Agente SQL do ERP. Pergunte em português (ou 'sair').")
    while True:
        try:
            pergunta = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if pergunta.lower() in {"sair", "exit", "quit"}:
            break
        if pergunta:
            responder(agente, pergunta)

    u = agente.uso_total
    print(f"{CINZA}tokens: {u['entrada']} entrada, {u['cache_lido']} do cache, {u['saida']} saída{RESET}")


if __name__ == "__main__":
    main()
