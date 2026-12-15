import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import warnings

from release_candidate import LANES, filename, collect, bundle, validate_jar, expected_minecraft

SHA="a"*40
VERSION="0.5.7"

def write_jar(path,loader,bucket="1.20.1",*,bad_id=False,helper=False,duplicate=False,wrong_range=False):
    mod_id="sharedworld" if bad_id else "twoweeksphase"
    minecraft="wrong" if wrong_range else expected_minecraft(loader,bucket)
    with zipfile.ZipFile(path,"w") as jar:
        jar.writestr("link/sharedworld/Main.class",b"fake test fixture")
        jar.writestr("link/sharedworld/SharedWorldDevHelperPolicy.class",b"legitimate runtime policy")
        jar.writestr("sharedworld.mixins.json","{}")
        jar.writestr("sharedworld-versioned.mixins.json","{}")
        if loader=="fabric":
            jar.writestr("fabric.mod.json",json.dumps({"id":mod_id,"version":VERSION,
                "environment":"client","depends":{"fabricloader":">=0.18.2","minecraft":minecraft}}))
        else:
            name="META-INF/mods.toml" if loader=="forge" else "META-INF/neoforge.mods.toml"
            jar.writestr(name,'[[mods]]\nmodId="'+mod_id+'"\nversion="'+VERSION+'"\n'
                '[[dependencies.twoweeksphase]]\nmodId="'+loader+'"\nversionRange="*"\n'
                '[[dependencies.twoweeksphase]]\nmodId="minecraft"\nversionRange="'+minecraft+'"\n')
        if helper:jar.writestr("link/sharedworld/devhelper/Test.class",b"helper")
        if duplicate:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                jar.writestr("sharedworld.mixins.json","{}")

class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.build=self.root/"build";self.build.mkdir()
        self.inputs=self.root/"candidates";self.inputs.mkdir()
        self.target=self.root/"bundle"

    def candidate(self,loader,bucket,revision=SHA):
        name=filename(loader,bucket,VERSION)
        write_jar(self.build/name,loader,bucket)
        with patch("release_candidate.source_version",return_value=VERSION):
            return collect(loader,bucket,revision,self.inputs/(loader+"-"+bucket),self.build)

    def complete(self):
        for loader,buckets in LANES.items():
            for bucket in buckets:self.candidate(loader,bucket)

    def test_complete_matrix(self):
        self.complete()
        self.assertEqual(bundle(self.inputs,self.target,SHA),13)
        doc=json.loads((self.target/"release-candidate.json").read_text())
        self.assertEqual(len(doc["files"]),13)
        self.assertEqual(len(list(self.target.glob("*.jar"))),13)
        self.assertEqual(doc["source_sha"],SHA)
        self.assertEqual(len((self.target/"SHA256SUMS").read_text().splitlines()),13)
        with self.assertRaises(FileExistsError):bundle(self.inputs,self.target,SHA)

    def test_incomplete_or_wrong_revision_refused(self):
        self.candidate("fabric","1.20.1")
        with self.assertRaises(ValueError):bundle(self.inputs,self.target,SHA)
        self.assertFalse(self.target.exists())
        with self.assertRaises(ValueError):bundle(self.inputs,self.target,"b"*40)

    def test_tampered_jar_refused(self):
        self.complete()
        jar=next((self.inputs/"fabric-1.20.1").glob("*.jar"))
        with jar.open("ab") as stream:stream.write(b"tamper")
        with self.assertRaisesRegex(ValueError,"checksum"):
            bundle(self.inputs,self.target,SHA)

    def test_wrong_identity_dev_helper_and_duplicate_entries(self):
        target=self.build/filename("fabric","1.20.1",VERSION)
        for kwargs in ({"bad_id":True},{"helper":True},{"duplicate":True},{"wrong_range":True}):
            write_jar(target,"fabric",**kwargs)
            with self.assertRaises(ValueError):validate_jar(target,"fabric","1.20.1",VERSION)

    def test_missing_exact_filename_refuses_sources_or_dev_jar(self):
        write_jar(self.build/"twoweeksphase-0.5.7+mc1.20.1-sources.jar","fabric")
        with patch("release_candidate.source_version",return_value=VERSION):
            with self.assertRaises(ValueError):collect("fabric","1.20.1",SHA,self.inputs/"lane",self.build)

    def test_lane_guard(self):
        with self.assertRaises(ValueError):filename("forge","26.3",VERSION)
        with self.assertRaises(ValueError):filename("fabric","../x",VERSION)

if __name__=="__main__":
    unittest.main()
