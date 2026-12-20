"""Fixtures only. Never interact with installed projects, models or real windows."""
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys


class Library(unittest.TestCase):
    def setUp(self):
        import toolbox
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.execute = lambda tool,**args: toolbox.execute(self.root,tool,args)

    def test_development(self):
        p = self.root/"a.py"
        p.write_text("def score(n: int):\n    '''Compute.'''\n    if n > 3: return 5\n    return 0\n")
        for name,marker in [("inspect_api","score"),("generate_documentation","Compute."),
                            ("analyze_complexity","score"),("generate_test_cases","4")]:
            self.assertIn(marker,str(self.execute(name,path=p.name)))
        log = self.root/"test.log"
        log.write_text('  File "a.py", line 2\nValueError: sample')
        self.assertIn("ValueError",str(self.execute("parse_traceback",path=log.name)))
        self.assertFalse(self.execute("validate_output",path="a.py",other=log.name)["equal"])
        with self.assertRaises(ValueError):
            self.execute("inspect_api",path="../outside.py")

    def test_math(self):
        self.assertEqual(self.execute("calculator",expression="sqrt(81)+2**3")["result"],17)
        for bad in ["__import__('os')","x.__class__","2**100000","[0]*10"]:
            with self.assertRaises(ValueError):
                self.execute("calculator",expression=bad)
        self.assertIn("6*x",self.execute("symbolic_math",expression="3*x**2+1",operation="differentiate")["result"])
        self.assertEqual(self.execute("statistical_analysis",values=[1,2,3])["mean"],2)
        self.assertEqual(self.execute("unit_converter",value=1,from_unit="km",to_unit="m")["result"],1000)
        self.assertAlmostEqual(self.execute("curve_fitting",values=[1,3,5],x=[0,1,2])["coefficients"][0],2)
        self.assertEqual(self.execute("monte_carlo",values=[3,3,3])["interval"],[3,3])
        (self.root/"a.csv").write_text("a,b\n1,\n2,3\n")
        self.assertIn("missing",str(self.execute("dataset_profile",path="a.csv")))

    def test_games_and_images(self):
        from PyQt5.QtGui import QImage
        for name,color in [("a.png",0xffff0000),("b.png",0xff00ff00)]:
            image = QImage(20,15,QImage.Format_ARGB32)
            image.fill(color)
            self.assertTrue(image.save(str(self.root/name)))
        self.assertEqual(self.execute("compare_screenshots",path="a.png",other="b.png")["changed_pixels"],300)
        self.execute("sprite_sheet",files=["a.png","b.png"],columns=2,output="sheet.png")
        self.assertEqual(self.execute("inspect_image",path="sheet.png")["width"],40)
        self.execute("plot_data",values=[1,2,3],output="chart.png")
        self.execute("generate_preview",path="chart.png",output="tiny.png")
        self.assertTrue((self.root/"tiny.png").is_file())
        with self.assertRaises(FileExistsError):
            self.execute("plot_data",values=[1,2,3],output="chart.png")
        self.assertEqual(self.execute("measure_fps",values=[20,20])["fps"],50)
        self.assertTrue(self.execute("collision_test",a=[0,0,4,4],b=[2,1,3,1])["collision"])
        self.assertEqual(self.execute("balance_analysis",values=[1,2,3,4],value=3)["win_rate"],0.5)
        (self.root/"mesh.obj").write_text("v 1 2 3\nv 0 1 1\nv 1 1 1\nf 1 2 3\n")
        self.assertEqual(self.execute("inspect_3d_model",path="mesh.obj")["faces"],1)
        (self.root/"ui.json").write_text(json.dumps(dict(width=10,height=10,elements=[
            dict(x=2,y=2,width=3,height=3),dict(x=3,y=3,width=12,height=2)])))
        self.assertTrue(self.execute("analyze_layout",path="ui.json")["overlaps"])

    def test_papers(self):
        (self.root/"a.txt").write_text("Results: the formula y = x + 2.")
        (self.root/"b.txt").write_text("Methods: the formula y = x + 3.")
        self.assertIn("formula",str(self.execute("extract_equations",path="a.txt")))
        self.assertIn("formula",str(self.execute("compare_papers",path="a.txt",other="b.txt")))
        self.assertIn("formula",str(self.execute("local_knowledge_search",query="formula",files=["a.txt"])))

    def test_isolated_execution_helpers(self):
        (self.root/"logic.py").write_text("def answer(): return 42\nprint(answer())")
        (self.root/"test_logic.py").write_text("import unittest,logic\nclass Logic(unittest.TestCase):\n"
                                             "    def test_answer(self): self.assertEqual(logic.answer(),42)\n")
        for name,key in [("run_tests","tests"),("code_coverage","coverage"),("performance_profile","profile"),
                         ("memory_profile","peak_bytes"),("simulate_game_logic","output"),("benchmark_compare","median_ms")]:
            args = {} if name in ("run_tests","code_coverage") else {"path":"logic.py","other":"logic.py"}
            result = subprocess.run([sys.executable,"-I","-B",str(Path(__file__).with_name("toolbox.py"))],
                                    input=json.dumps(dict(root=str(self.root),name=name,args=args)),
                                    capture_output=True,timeout=10,text=True,check=True)
            data = json.loads(result.stdout)
            self.assertIn(key,data,name)
            self.assertTrue(data["success"])
