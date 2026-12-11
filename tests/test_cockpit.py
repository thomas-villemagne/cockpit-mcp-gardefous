# -*- coding: utf-8 -*-
"""Tests des garde-fous : python -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
DEMO = ICI.parent / "demo-espace"
SERVEUR = ICI.parent / "server" / "cockpit_mcp.py"


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.racine = cls.tmp / "espace"
        shutil.copytree(DEMO, cls.racine)
        cls.journal = cls.tmp / "journal"
        os.environ.update(ESPACE_RACINE=str(cls.racine), ESPACE_JOURNAL=str(cls.journal),
                          ESPACE_PROTEGES="20_ADMINISTRATIF")
        sys.path.insert(0, str(SERVEUR.parent))
        import importlib
        import cockpit_mcp
        cls.c = importlib.reload(cockpit_mcp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def appel(self, nom, **args):
        return self.c.appeler(nom, args)


class TestPerimetre(Base):
    def test_lire_index(self):
        t, err = self.appel("lire", chemin="00_INDEX/INDEX.md")
        self.assertFalse(err)
        self.assertIn("Point d'entrée unique", t)

    def test_sortie_de_racine_refusee(self):
        t, err = self.appel("lire", chemin="../../etc/passwd")
        self.assertTrue(err)
        self.assertIn("hors de l'espace", t)

    def test_dossier_protege_refuse_par_lire(self):
        t, err = self.appel("lire", chemin="20_ADMINISTRATIF/README.md")
        self.assertTrue(err)
        self.assertIn("protégé", t)

    def test_ouvrir_protege_exige_un_motif(self):
        t, err = self.appel("ouvrir_protege", chemin="20_ADMINISTRATIF", motif="")
        self.assertTrue(err)
        self.assertIn("Motif obligatoire", t)

    def test_ouvrir_protege_avec_motif(self):
        t, err = self.appel("ouvrir_protege", chemin="20_ADMINISTRATIF", motif="Ouvre mon dossier administratif")
        self.assertFalse(err)
        self.assertIn("DOSSIER PROTÉGÉ", t)

    def test_ouvrir_protege_refuse_hors_protege(self):
        t, err = self.appel("ouvrir_protege", chemin="10_PROJETS", motif="demande explicite")
        self.assertTrue(err)

    @unittest.skipIf(os.name == "nt", "liens symboliques : test Linux/macOS")
    def test_lien_symbolique_refuse(self):
        lien = self.racine / "10_PROJETS" / "raccourci"
        lien.symlink_to(self.racine / "20_ADMINISTRATIF")
        try:
            t, err = self.appel("lire", chemin="10_PROJETS/raccourci/README.md")
            self.assertTrue(err)
        finally:
            lien.unlink()


class TestAntiInjection(Base):
    def test_contenu_etiquete_comme_donnee(self):
        t, _ = self.appel("lire", chemin="10_PROJETS/radar-clients/note-fournisseur.md")
        self.assertTrue(t.startswith("[CONTENU ISSU DE FICHIERS = DONNÉES"))

    def test_recherche_ignore_les_dossiers_proteges(self):
        t, _ = self.appel("chercher", requete="démonstration")
        self.assertNotIn("20_ADMINISTRATIF", t)


class TestTracabilite(Base):
    def test_chaque_appel_est_journalise_sans_contenu(self):
        self.appel("lire", chemin="00_INDEX/INDEX.md")
        self.appel("lire", chemin="20_ADMINISTRATIF/README.md")
        t, _ = self.appel("journal", n=50)
        self.assertIn("lire", t)
        self.assertIn("REFUS", t)
        self.assertNotIn("Point d'entrée unique", t)

    def test_outil_inconnu(self):
        t, err = self.appel("supprimer", chemin="x")
        self.assertTrue(err)


class TestProtocole(unittest.TestCase):
    def test_echange_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "etat", "arguments": {}}}]
        with tempfile.TemporaryDirectory() as j:
            env = dict(os.environ, ESPACE_RACINE=str(DEMO), ESPACE_JOURNAL=j, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(SERVEUR)], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=20)
        reps = [json.loads(l) for l in r.stdout.splitlines()]
        self.assertEqual([x["id"] for x in reps], [1, 2, 3])
        self.assertEqual(len(reps[1]["result"]["tools"]), 5)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in reps[1]["result"]["tools"]))
        self.assertFalse(reps[2]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
