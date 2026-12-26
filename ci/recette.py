"""Recette synthétique et indépendante des sources applicatives."""
import os
import sys
import tempfile
from pathlib import Path
import subprocess as sp
import importlib.util
import hashlib

BASE=Path.cwd()
case=sys.argv[1]
negative=(BASE/"ci/scenario.txt").read_text().strip()=="echec"
with tempfile.TemporaryDirectory() as work:
    os.chdir(work)
    spec=importlib.util.spec_from_file_location('controle',BASE/'ci/delta/controle.py')
    c=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    def git(*args):
        return c.git(*args).strip()
    def commit():
        git('add','.')
        git('-c','user.name=Atelier','-c','user.email=atelier@example.invalid','commit','-qm','recette synthétique')
    git('init','-b','recette')
    Path('ci/delta').mkdir(parents=True)
    Path('ci/delta/controle.py').touch()
    Path("test.js").write_text("require('node:assert').strictEqual(2+2,4)\n")
    commit()
    first=git('rev-parse','HEAD')
    c.temp=Path(work)/'sortie'
    if negative:
        Path("test.js").write_text("require('node:assert').strictEqual(2+2,5)\n")
        Path("syntax.js").write_text("const = ;\n")
        Path("fictif.txt").write_text("github_token = ghp_"+hashlib.sha256(b"atelier-delta-synthetic-only").hexdigest()[:36]+"\n")
    else:
        Path("syntax.js").write_text("const n = 2;\n")
    commit()
    c.temp.mkdir()
    os.environ['DELTA_BASE']=first
    c.previous({'base':first})
    if case=="syntaxe":c.lint_files({".js"},["node","--check"],"Syntaxe","Vérifier la déclaration de constante.")
    elif case=="secret":c.leaks()
    elif case=="tests":
        c.unit("Tests JS",[sys.executable,"-c","import sys,subprocess as s; f=open(sys.argv[1],'w'); r=s.run(['node','--test','--test-reporter=junit','test.js'],stdout=f);f.close();sys.exit(r.returncode)"],Path("."),"test.js")
    elif case=="absent":
        if negative:c.phase("Outil absent",c.run,["outil-delta-fictif-absent"])
        else:c.execute("Node",["node","--version"],Path("."),"test.js","Vérifier Node.")
    elif case=="aucun":
        c.php({"tests":False},Path("."),"phpunit")
        if c.rows[-1][1]!="Non applicable":raise RuntimeError("suite vide")
    else:raise ValueError(case)
    rc=c.summary()
    os.chdir(BASE)
    sys.exit(rc)
