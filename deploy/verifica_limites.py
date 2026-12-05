"""Confere os tetos de recurso do compose da VPS (auditoria de 05/12/2026), ja resolvido pelo Compose.

    docker compose -f deploy/compose.yaml config --format json | python3 deploy/verifica_limites.py

A VM e dividida com o site da GWNext: um vazamento de memoria de qualquer lado leva o kernel a matar
processos ao acaso. Por isso:
- TODO servico (tambem um que entrar amanha) tem mem_limit entre 1 byte e 32 GiB, memswap_limit igual
  a ele (o conteiner nao usa o swap do host) e pids_limit positivo;
- o postgres tem oom_score_adj negativo e maior que -1000 (o OOM killer o escolhe por ultimo, mas um
  vazamento nele ainda pode ser contido); nenhum outro servico mexe no oom_score_adj;
- ninguem usa oom_kill_disable nem privileged.

So as chaves classicas (mem_limit, memswap_limit, pids_limit) contam: um teto escrito em
deploy.resources.limits e reprovado de proposito, para o compose ter uma forma so de dizer o teto.
Rode o `config` com --profile '*', senao os servicos de perfil ficam de fora.

Le o JSON na entrada padrao (ou em --config <arquivo>). Sai com 0 se esta certo e 1 se nao esta.
So biblioteca padrao, como os outros utilitarios do repositorio.
"""
import json
import re
import sys

MAX_MEMORIA = 32 * 1024**3
UNIDADES = {"": 1, "b": 1, "k": 1024, "kb": 1024, "m": 1024**2, "mb": 1024**2, "g": 1024**3, "gb": 1024**3}


def bytes_de(valor):
    """Bytes de um mem_limit (o `config` devolve texto em bytes; o YAML aceita 2g, 256m). None se ilegivel."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return valor
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]*)\s*", str(valor if valor is not None else ""))
    if not m or m.group(2).lower() not in UNIDADES:
        return None
    return float(m.group(1)) * UNIDADES[m.group(2).lower()]


def verificar(config):
    """Devolve a lista de problemas (vazia = tudo certo)."""
    problemas = []
    servicos = (config or {}).get("services") or {}
    if not servicos:
        problemas.append("o compose nao tem servicos")
    if "postgres" not in servicos and servicos:
        problemas.append('o compose nao tem o servico "postgres"')

    for nome, s in servicos.items():
        memoria = bytes_de(s.get("mem_limit"))
        if memoria is None or not 0 < memoria <= MAX_MEMORIA:
            problemas.append(f"o {nome} precisa de mem_limit entre 1 byte e 32 GiB (veio {s.get('mem_limit', 'nada')})")
        if memoria is None or memoria <= 0 or bytes_de(s.get("memswap_limit")) != memoria:
            problemas.append(
                f"o {nome} precisa de memswap_limit igual ao mem_limit (sem swap no conteiner; veio {s.get('memswap_limit', 'nada')})"
            )
        pids = s.get("pids_limit")
        if isinstance(pids, bool) or not isinstance(pids, int) or pids <= 0:
            problemas.append(f"o {nome} precisa de pids_limit positivo (veio {pids if pids is not None else 'nada'})")
        if s.get("oom_kill_disable") is True:
            problemas.append(f"o {nome} nao pode usar oom_kill_disable (o host inteiro pagaria)")
        if s.get("privileged") is True:
            problemas.append(f"o {nome} nao pode usar privileged")
        adj = s.get("oom_score_adj")
        if nome == "postgres":
            if isinstance(adj, bool) or not isinstance(adj, int) or not -1000 < adj < 0:
                problemas.append(f"o postgres precisa de oom_score_adj negativo e maior que -1000 (veio {adj if adj is not None else 'nada'})")
        elif adj not in (None, 0):
            problemas.append(f"o {nome} nao pode mexer no oom_score_adj (so o postgres tem prioridade)")
    return problemas


def main(argv):
    if "--config" in argv:
        i = argv.index("--config")
        if i + 1 >= len(argv):
            print("uso: verifica_limites.py [--config <arquivo.json>]  (sem --config, le a entrada padrao)", file=sys.stderr)
            return 2
        with open(argv[i + 1], encoding="utf-8") as f:
            texto = f.read()
    else:
        texto = sys.stdin.read()
    problemas = verificar(json.loads(texto))
    for p in problemas:
        print(f"ERRO: {p}", file=sys.stderr)
    if problemas:
        return 1
    print("ok: todo servico com teto de memoria (sem swap) e de processos, e o postgres por ultimo no OOM killer")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
