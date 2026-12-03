import json
import subprocess
import sys
import unittest
from src.wordcount import count_words

class ContractTests(unittest.TestCase):
    def test_helper(self):
        self.assertEqual(count_words('one two three'),3)
        self.assertEqual(count_words(''),0)
    def call_cli(self,*args):
        return subprocess.run([sys.executable,'-B','-m','src.cli',*args],capture_output=True,text=True,timeout=5)
    def test_cli(self):
        for text,expected in [('one two',2),('  three words here  ',3),('',0)]:
            with self.subTest(text=text):
                result=self.call_cli(text)
                self.assertEqual(result.returncode,0)
                self.assertEqual(result.stdout.strip(),str(expected))
    def test_json(self):
        result=self.call_cli('one two three','--json')
        self.assertEqual(result.returncode,0)
        self.assertEqual(json.loads(result.stdout),{'count':3})
    def test_bad_option(self):
        self.assertEqual(self.call_cli('word','--unknown').returncode,2)
