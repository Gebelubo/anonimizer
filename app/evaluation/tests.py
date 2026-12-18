"""
Quick behaviour tests (unittest: nothing extra to install).

Usage, from the program folder:
    .venv/bin/python evaluation/tests.py          (Linux/Mac)
    .venv\\Scripts\\python evaluation\\tests.py      (Windows)
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import Anonymizer  # noqa: E402

A = None


def setUpModule():
    global A
    A = Anonymizer(optional={"transformers": False, "gliner": False})


class Pseudonymization(unittest.TestCase):
    def test_user_example(self):
        r = A.process("Olá meu nome é Gabriel e moro em fortaleza", "pseudo")
        self.assertEqual(r.text, "Olá meu nome é PESSOA_1 e moro em LOCAL_1")
        self.assertEqual(r.mapping, {"PESSOA_1": "Gabriel", "LOCAL_1": "fortaleza"})

    def test_same_person_same_alias(self):
        r = A.process("Maria Fernanda Souza ligou. Depois a Maria mandou e-mail.", "pseudo")
        self.assertEqual(r.text.count("PESSOA_1"), 2)
        self.assertNotIn("PESSOA_2", r.text)

    def test_name_that_is_also_a_city(self):
        r = A.process("Mariana Souza mora em Mariana, MG.", "pseudo")
        self.assertEqual(r.text, "PESSOA_1 mora em LOCAL_1.")


class FullAnonymization(unittest.TestCase):
    def test_lowercase(self):
        r = A.process("me chamo lucas oliveira e moro em belo horizonte", "total")
        self.assertEqual(r.text, "me chamo [PESSOA] e moro em [LOCAL]")

    def test_brazilian_documents(self):
        r = A.process("CPF 529.982.247-25, CNPJ 11.222.333/0001-81, CNH 10000000091, "
                      "processo 7647994-86.2026.8.10.0324, email a.b@c.com.br", "total")
        self.assertEqual(r.text, "CPF [CPF], CNPJ [CNPJ], CNH [CNH], processo [PROCESSO], email [EMAIL]")

    def test_street_address_with_number(self):
        r = A.process("Moro na Rua das Flores, 123, apto 45.", "total")
        self.assertNotIn("123", r.text)
        self.assertNotIn("Flores", r.text)


class CredentialsAndCodes(unittest.TestCase):
    def test_labeled_values_without_format(self):
        text = ("• Código PIN: 7392\n• Senha: M4ri@na!8372#X\n• CNH: 84729361582\n"
                "• Endereço MAC: 02:8F:3A:7B:92:CD\n• Diagnóstico: CID-10 F41.1")
        out = A.process(text, "total").text
        for secret in ("7392", "M4ri@na", "84729361582", "02:8F", "F41.1"):
            self.assertNotIn(secret, out)
        for label in ("Código PIN", "Senha", "CNH", "Endereço MAC", "Diagnóstico"):
            self.assertIn(label, out)  # the label stays, only the value goes

    def test_codes_in_sentences(self):
        r = A.process("Prontuário PRONT-2026-83726, pedido 12345678901, chassi 9BWZZZ377VT482736.", "total")
        self.assertEqual(r.text, "Prontuário [CÓDIGO], pedido [CÓDIGO], chassi [CHASSI].")

    def test_chat_speaker_is_still_a_name(self):
        self.assertEqual(A.process("Maria: oi, tudo bem?", "total").text, "[PESSOA]: oi, tudo bem?")


class LocalAI(unittest.TestCase):
    """The Ollama integration, against a fake server (evaluation/fake_ollama.py)."""

    @classmethod
    def setUpClass(cls):
        import fake_ollama
        cls.server, cls.url = fake_ollama.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_models_listed(self):
        import slm
        self.assertEqual(slm.list_models(self.url), ["fake-pii:1b"])

    def test_detects_free_text_and_ignores_invented_items(self):
        import slm
        det = slm.SLMDetector(self.url, "fake-pii:1b")
        text = "A paciente foi diagnosticada com diabetes mellitus tipo 2."
        found = [text[e.start:e.end] for e in det.detect(text)]
        self.assertEqual(found, ["diabetes mellitus"])  # "Fulano Inventado" is not in the text

    def test_unreachable_server_does_not_break_anything(self):
        import slm
        det = slm.SLMDetector("http://127.0.0.1:9", "fake-pii:1b", timeout=2)
        self.assertEqual(det.detect("texto qualquer"), [])
        self.assertIn("Não foi possível falar com o Ollama", det.last_error)

    def test_engine_with_local_ai(self):
        cfg = {"slm": {"enabled": True, "url": self.url, "model": "fake-pii:1b"}}
        A.engine.apply_settings(cfg)
        try:
            text = "Mariana tem ansiedade generalizada."
            self.assertEqual(A.process(text, "total", use_slm=False).text, "[PESSOA] tem ansiedade generalizada.")
            self.assertEqual(A.process(text, "total").text, "[PESSOA] tem [DADO_SENSÍVEL].")
        finally:
            A.engine.apply_settings({})


class NoFalsePositives(unittest.TestCase):
    SENTENCES = [
        "Feliz natal! Comprei uma camisa rosa e visitei a fortaleza medieval.",
        "A esperança é a última que morre.",
        "Hoje o sol está forte e o mar está calmo.",
        "Clique em Salvar e depois em Enviar para concluir.",
        "Foram 12345678901 acessos e R$ 1.500,00 de receita em 2024.",
    ]

    def test_sentences_without_personal_data(self):
        for s in self.SENTENCES:
            with self.subTest(s=s):
                self.assertEqual(A.process(s, "total").text, s)


class Pdf(unittest.TestCase):
    def test_text_pdf_is_redacted(self):
        import pymupdf
        import pdf_anonymizer

        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "in.pdf", Path(tmp) / "out.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((72, 100), "Meu nome é Gabriel e moro em fortaleza.", fontsize=12)
            page.insert_text((72, 130), "CPF 529.982.247-25. O contrato vence amanhã.", fontsize=12)
            doc.save(src)
            report = pdf_anonymizer.anonymize_pdf(src, dst, A, mode="total")
            text = pymupdf.open(dst)[0].get_text()
            for secret in ("Gabriel", "fortaleza", "529.982.247-25"):
                self.assertNotIn(secret, text)
            self.assertIn("contrato vence", text)
            self.assertEqual(report["pages"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
