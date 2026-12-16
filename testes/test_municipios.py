#!/usr/bin/env python3
"""Testes offline da frente municípios (sem rede): slug, períodos,
conferência de percentuais e renderização de 'não verificado'."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import coletar_municipios as cm  # noqa: E402
import gerar_municipios as gm  # noqa: E402


class TestMunicipios(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(cm.slug("São Paulo"), "sao-paulo")
        self.assertEqual(cm.slug("Alta Floresta D'Oeste"), "alta-floresta-d-oeste")

    def test_periodos(self):
        self.assertEqual(cm.periodos_rreo(date(2026, 12, 15))[0], (2026, 5))
        self.assertEqual(cm.periodos_rgf(date(2026, 12, 15), "Q")[0], (2026, 2))
        self.assertEqual(cm.periodos_rgf(date(2026, 12, 15), "S")[0], (2026, 1))
        self.assertEqual(cm.periodos_rreo(date(2027, 1, 10))[0], (2026, 6))

    def test_conferencia_sem_divergencia(self):
        registro = {"rgf": {"pessoal": {"despesaTotal12Meses": 50.0, "rclAjustada": 100.0,
                                        "percentualRclDeclarado": 50.0,
                                        "limiteMaximoValor": 54.0,
                                        "limiteMaximoPercentual": 54.0},
                            "divida": {"dividaConsolidadaLiquida": 30.0,
                                       "rclAjustadaEndividamento": 100.0,
                                       "percentualRclDeclarado": 30.0}}}
        divs, n = cm.conferir({"ibge": "1", "nome": "X", "uf": "RR"}, registro)
        self.assertEqual((divs, n), ([], 3))

    def test_conferencia_registra_divergencia(self):
        registro = {"rgf": {"pessoal": {"despesaTotal12Meses": 50.0, "rclAjustada": 100.0,
                                        "percentualRclDeclarado": 49.99},
                            "divida": None}}
        divs, _ = cm.conferir({"ibge": "1", "nome": "X", "uf": "RR"}, registro)
        self.assertEqual(len(divs), 1)
        self.assertEqual(divs[0]["diferencaPontosPercentuais"], 0.01)

    def test_ausencia_nunca_zero(self):
        html = gm.bloco_siconfi(None)
        self.assertIn("Não verificado", html)
        self.assertNotIn("R$ 0,00", html)
        html = gm.bloco_eleitos(None)
        self.assertIn("Não verificado", html)

    def test_formatos(self):
        self.assertEqual(gm.brl(1234567.89), "R$ 1.234.567,89")
        self.assertEqual(gm.brl(None), "não verificado")
        self.assertEqual(gm.pct(22.44), "22,44%")


if __name__ == "__main__":
    unittest.main()
