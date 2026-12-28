"""O loop do agente: pergunta -> Claude escolhe ferramentas -> resultados -> resposta.

O loop é escrito à mão (sem framework) para ficar claro como um agente funciona:
1. Manda a conversa + as ferramentas disponíveis para o Claude.
2. Se ele pedir ferramentas (stop_reason == "tool_use"), executa e devolve os resultados.
3. Repete até ele responder em texto (stop_reason == "end_turn").
"""

from dataclasses import dataclass, field
from typing import Callable

import anthropic

from .ferramentas import DEFINICOES, BancoERP, ErroFerramenta

MODELO = "claude-opus-5-6"
MAX_PASSOS = 15  # rodadas de ferramentas por pergunta, para não entrar em loop infinito


def montar_prompt_sistema(data_referencia: str) -> str:
    return f"""Você é um analista de dados que responde perguntas sobre o banco de dados de um ERP \
(clientes, vendedores, produtos, pedidos, itens de pedido e chamados de suporte).

Como trabalhar:
- Se ainda não conhece as tabelas envolvidas, use listar_tabelas e descrever_tabela antes de escrever SQL.
- Escreva SQL no dialeto SQLite. Datas estão em texto AAAA-MM-DD; use date(), julianday() e strftime().
- A data de hoje, para este banco, é {data_referencia}. Use essa data, não date('now').
- Se uma consulta der erro, leia a mensagem, corrija e tente de novo.
- Confira se o resultado faz sentido antes de responder (por exemplo, totais negativos ou vazios).

Como responder:
- Responda em português, de forma direta, com os números que vieram do banco. Nunca invente valores.
- Valores em dinheiro no formato R$ 1.234,56.
- Se o banco não tiver a informação, diga isso claramente.
- No fim, mostre o SQL principal usado num bloco ```sql.
"""


@dataclass
class Evento:
    """Algo que aconteceu no loop, para a interface mostrar ao usuário."""
    tipo: str            # "ferramenta", "resultado", "erro_ferramenta"
    nome: str = ""
    detalhe: str = ""


@dataclass
class AgenteSQL:
    banco: BancoERP
    data_referencia: str
    modelo: str = MODELO
    esforco: str = "medium"            # low | medium | high | xhigh | max
    ao_evento: Callable[[Evento], None] = lambda e: None
    client: anthropic.Anthropic = field(default_factory=anthropic.Anthropic)
    mensagens: list = field(default_factory=list)
    uso_total: dict = field(default_factory=lambda: {"entrada": 0, "saida": 0, "cache_lido": 0})

    def perguntar(self, pergunta: str) -> str:
        # O histórico só cresce (append-only): o modelo vê as perguntas anteriores
        # e o cache de prompt continua valendo.
        self.mensagens.append({"role": "user", "content": pergunta})
        sistema = montar_prompt_sistema(self.data_referencia)

        for _ in range(MAX_PASSOS):
            resposta = self.client.beta.messages.create(
                model=self.modelo,
                max_tokens=16000,
                system=sistema,
                tools=DEFINICOES,
                messages=self.mensagens,
                output_config={"effort": self.esforco},
                cache_control={"type": "ephemeral"},
                # Se o modelo recusar por política, a API tenta outro modelo recomendado.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            self._somar_uso(resposta.usage)

            # Guarda a resposta inteira (texto, chamadas de ferramenta e blocos de raciocínio).
            self.mensagens.append({"role": "assistant", "content": resposta.content})

            if resposta.stop_reason == "end_turn":
                return _texto(resposta)

            if resposta.stop_reason == "pause_turn":
                continue

            if resposta.stop_reason == "refusal":
                return "O modelo recusou responder essa pergunta."

            if resposta.stop_reason == "max_tokens":
                return _texto(resposta) + "\n\n[resposta cortada: limite de tokens atingido]"

            if resposta.stop_reason != "tool_use":
                raise RuntimeError(f"Parada inesperada: {resposta.stop_reason}")

            # Executa todas as ferramentas pedidas e devolve os resultados numa única mensagem.
            resultados = []
            for bloco in resposta.content:
                if bloco.type != "tool_use":
                    continue
                self.ao_evento(Evento("ferramenta", bloco.name, bloco.input.get("sql") or bloco.input.get("tabela", "")))
                try:
                    conteudo = self.banco.executar(bloco.name, bloco.input)
                    resultados.append({"type": "tool_result", "tool_use_id": bloco.id, "content": conteudo})
                    self.ao_evento(Evento("resultado", bloco.name, conteudo))
                except ErroFerramenta as e:
                    resultados.append({"type": "tool_result", "tool_use_id": bloco.id,
                                       "content": str(e), "is_error": True})
                    self.ao_evento(Evento("erro_ferramenta", bloco.name, str(e)))
            self.mensagens.append({"role": "user", "content": resultados})

        return f"Parei depois de {MAX_PASSOS} rodadas de ferramentas sem chegar numa resposta."

    def _somar_uso(self, uso) -> None:
        self.uso_total["entrada"] += uso.input_tokens + (uso.cache_creation_input_tokens or 0)
        self.uso_total["cache_lido"] += uso.cache_read_input_tokens or 0
        self.uso_total["saida"] += uso.output_tokens


def _texto(resposta) -> str:
    return "\n".join(b.text for b in resposta.content if b.type == "text").strip()
