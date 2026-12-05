"""Prova que deploy/verifica_limites.py reprova cada jeito de errar os tetos do compose da VPS."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(AQUI, "..", "verifica_limites.py")
sys.path.insert(0, os.path.join(AQUI, ".."))
import verifica_limites  # noqa: E402

GIB = 1024**3
MIB = 1024**2
NOMES = ["postgres", "ollama", "ollama-init", "clamav", "backend", "frontend", "agroconia-caddy"]


def teto(b):
    # Como o `docker compose config --format json` devolve: em bytes, como texto.
    return {"mem_limit": str(b), "memswap_limit": str(b)}


BOM = {
    "services": {
        "postgres": {**teto(2 * GIB), "pids_limit": 512, "oom_score_adj": -500},
        "ollama": {**teto(8 * GIB), "pids_limit": 512},
        "ollama-init": {**teto(512 * MIB), "pids_limit": 128},
        "clamav": {**teto(4 * GIB), "pids_limit": 256},
        "backend": {**teto(4 * GIB), "pids_limit": 1024},
        "frontend": {**teto(256 * MIB), "pids_limit": 256},
        "agroconia-caddy": {**teto(256 * MIB), "pids_limit": 256},
    }
}


def com(mudar):
    c = copy.deepcopy(BOM)
    mudar(c["services"])
    return c


class VerificaLimites(unittest.TestCase):
    def problemas(self, config):
        return verifica_limites.verificar(config)

    def test_aprova_o_compose_certo(self):
        self.assertEqual(self.problemas(BOM), [])

    def test_aceita_a_forma_do_yaml_e_numero(self):
        def mudar(s):
            s["postgres"]["mem_limit"] = "2g"
            s["frontend"]["mem_limit"] = "256m"
            s["frontend"]["memswap_limit"] = "256m"
            s["backend"]["mem_limit"] = 4 * GIB

        self.assertEqual(self.problemas(com(mudar)), [])

    def test_reprova_servico_sem_mem_limit(self):
        for nome in NOMES:
            with self.subTest(nome=nome):
                p = self.problemas(com(lambda s: s[nome].pop("mem_limit")))
                self.assertTrue(any(f"o {nome} precisa de mem_limit" in x for x in p), p)

    def test_reprova_servico_sem_pids_limit_ou_sem_teto(self):
        for nome in NOMES:
            for valor in (None, -1, 0, True):
                with self.subTest(nome=nome, valor=valor):
                    def mudar(s, nome=nome, valor=valor):
                        if valor is None:
                            s[nome].pop("pids_limit")
                        else:
                            s[nome]["pids_limit"] = valor

                    p = self.problemas(com(mudar))
                    self.assertTrue(any(f"o {nome} precisa de pids_limit" in x for x in p), p)

    def test_reprova_servico_que_usa_o_swap_do_host(self):
        for nome in NOMES:
            for valor in (None, "-1", str(64 * GIB)):
                with self.subTest(nome=nome, valor=valor):
                    def mudar(s, nome=nome, valor=valor):
                        if valor is None:
                            s[nome].pop("memswap_limit")
                        else:
                            s[nome]["memswap_limit"] = valor

                    p = self.problemas(com(mudar))
                    self.assertTrue(any(f"o {nome} precisa de memswap_limit" in x for x in p), p)

    def test_reprova_servico_novo_sem_teto(self):
        p = self.problemas(com(lambda s: s.update({"novo": {"pids_limit": 64}})))
        self.assertTrue(any("o novo precisa de mem_limit" in x for x in p), p)

    def test_reprova_mem_limit_absurdo_zero_ou_ilegivel(self):
        for valor in (str(64 * GIB), "0", "muito", True):
            with self.subTest(valor=valor):
                p = self.problemas(com(lambda s: s["backend"].update({"mem_limit": valor})))
                self.assertTrue(any("o backend precisa de mem_limit" in x for x in p), p)

    def test_reprova_postgres_sem_prioridade_ou_fora_da_escolha(self):
        for valor in (None, 0, 10, -1000, True):
            with self.subTest(valor=valor):
                def mudar(s, valor=valor):
                    if valor is None:
                        s["postgres"].pop("oom_score_adj")
                    else:
                        s["postgres"]["oom_score_adj"] = valor

                p = self.problemas(com(mudar))
                self.assertTrue(any("oom_score_adj" in x for x in p), p)

    def test_reprova_outro_servico_mexendo_no_oom_score_adj(self):
        p = self.problemas(com(lambda s: s["ollama"].update({"oom_score_adj": -500})))
        self.assertTrue(any("o ollama nao pode mexer no oom_score_adj" in x for x in p), p)

    def test_reprova_oom_kill_disable_e_privileged(self):
        p = self.problemas(com(lambda s: s["clamav"].update({"oom_kill_disable": True})))
        self.assertTrue(any("oom_kill_disable" in x for x in p), p)
        p = self.problemas(com(lambda s: s["frontend"].update({"privileged": True})))
        self.assertTrue(any("privileged" in x for x in p), p)

    def test_reprova_compose_vazio_ou_sem_postgres(self):
        self.assertTrue(self.problemas({"services": {}}))
        self.assertTrue(self.problemas(com(lambda s: s.pop("postgres"))))

    def test_linha_de_comando_sai_com_1_e_0(self):
        with tempfile.TemporaryDirectory() as pasta:
            certo = os.path.join(pasta, "certo.json")
            errado = os.path.join(pasta, "errado.json")
            with open(certo, "w", encoding="utf-8") as f:
                json.dump(BOM, f)
            with open(errado, "w", encoding="utf-8") as f:
                json.dump(com(lambda s: s["backend"].pop("mem_limit")), f)
            ok = subprocess.run([sys.executable, SCRIPT, "--config", certo], capture_output=True, text=True)
            ruim = subprocess.run([sys.executable, SCRIPT, "--config", errado], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("ok", ok.stdout)
        self.assertEqual(ruim.returncode, 1)
        self.assertIn("o backend precisa de mem_limit", ruim.stderr)

    def test_config_sem_arquivo_explica_o_uso(self):
        r = subprocess.run([sys.executable, SCRIPT, "--config"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("uso:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
