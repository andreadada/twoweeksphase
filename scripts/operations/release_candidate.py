#!/usr/bin/env python3
"""Collect exactly one validated production mod JAR per supported build lane.

No upload, publication, signing, or network access. The workflow explicitly
opts into temporary CI artifacts; local usage produces the same file layout.
The hashes provide integrity checks, not a publisher signature.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[2]
LANES = {
    "fabric": ("1.20.1","1.21.1","1.21.6","1.21.9","1.21.11","26.1","26.2","26.3"),
    "forge": ("1.20.1",),
    "neoforge": ("1.21.1","1.21.6","1.21.9","1.21.11"),
}
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?")
CHUNK = 1024 * 1024
MAX_JAR = 128 * CHUNK

def require(condition, message):
    if not condition:
        raise ValueError(message)

def project_dir(loader,bucket):
    require(loader in LANES and bucket in LANES[loader], "Unsupported build lane")
    path=ROOT/"packages/fabric"
    if loader!="fabric":return path/loader
    if bucket.startswith("26."):return path/"modern"
    return path

def source_version(project):
    raw=(project/"gradle.properties").read_text()
    versions=re.findall(r"^mod_version=(\S+)$",raw,re.MULTILINE)
    require(len(versions)==1 and VERSION.fullmatch(versions[0]),"Invalid mod version")
    return versions[0]

def filename(loader,bucket,version):
    require(loader in LANES and bucket in LANES[loader],"Unsupported build lane")
    require(bool(VERSION.fullmatch(version)),"Invalid mod version")
    suffix="" if loader=="fabric" else "-"+loader
    return "twoweeksphase-"+version+"+mc"+bucket+suffix+".jar"

def expected_minecraft(loader,bucket):
    data=json.loads((ROOT/"packages/fabric/buckets.json").read_text())
    matches=[b for b in data["buckets"] if b["name"]==bucket]
    require(len(matches)==1,"Unknown Minecraft bucket")
    config=matches[0]
    value=config["minecraftRange"]
    if loader=="fabric":return value
    require(loader in config,"Loader not configured for bucket")
    match=re.fullmatch(r">=([^ ]+) <([^ ]+)",value)
    require(match is not None,"Unsupported Minecraft range")
    return "["+match.group(1)+","+match.group(2)+")"

def sha256(path):
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(CHUNK),b""):digest.update(chunk)
    return digest.hexdigest()

def regular(path):
    require(path.is_file() and not path.is_symlink(),"Expected a regular file")
    return path

def validate_jar(path,loader,bucket,version):
    regular(path)
    require(path.name==filename(loader,bucket,version),"Unexpected production JAR filename")
    require(0<path.stat().st_size<=MAX_JAR,"JAR size outside candidate bounds")
    with zipfile.ZipFile(path) as jar:
        names=jar.namelist()
        require(len(set(names))==len(names),"Duplicate ZIP entry")
        require(not any(n.startswith("/") or ".." in n.split("/") or "\\" in n for n in names),
                "Unsafe ZIP member")
        require(not any("/devhelper/" in n.lower() or "/devhelpere2e/" in n.lower() or "dev-e2e.mixins.json" in n.lower() or "dev-helper.mixins.json" in n.lower()
                        for n in names),"Development helper included in candidate")
        require(any(n.endswith(".class") for n in names),"No compiled classes")
        require("sharedworld.mixins.json" in names and "sharedworld-versioned.mixins.json" in names,
                "Missing runtime mixin configuration")
        def metadata(name):
            info=jar.getinfo(name)
            require(info.file_size<256*1024,"Metadata too large")
            return jar.read(info).decode("utf-8")
        if loader=="fabric":
            mod=json.loads(metadata("fabric.mod.json"))
            require(mod.get("id")=="twoweeksphase" and mod.get("version")==version,
                    "Unexpected Fabric identity")
            require(mod.get("environment")=="client","Unexpected Fabric environment")
            require("fabricloader" in mod.get("depends",{}),"Missing Fabric dependency")
            minecraft=mod["depends"]["minecraft"]
        else:
            name="META-INF/mods.toml" if loader=="forge" else "META-INF/neoforge.mods.toml"
            mod=tomllib.loads(metadata(name))
            mods=mod.get("mods",[])
            require(len(mods)==1 and mods[0].get("modId")=="twoweeksphase"
                    and mods[0].get("version")==version,"Unexpected Forge-family identity")
            deps=mod["dependencies"]["twoweeksphase"]
            require(any(d.get("modId")==loader for d in deps),"Wrong loader dependency")
            minecraft=next(d["versionRange"] for d in deps if d.get("modId")=="minecraft")
        require(minecraft==expected_minecraft(loader,bucket), "Unexpected Minecraft version range")
        require(jar.testzip() is None,"Corrupt ZIP payload")
    return minecraft

def new_dir(path):
    path=Path(path)
    path.mkdir(parents=False,exist_ok=False)
    return path

def collect(loader,bucket,revision,output,build_dir=None):
    require(bool(SHA.fullmatch(revision)),"Expected full source SHA")
    project=project_dir(loader,bucket)
    version=source_version(project)
    expected=filename(loader,bucket,version)
    source=Path(build_dir or project/"build/libs")/expected
    minecraft=validate_jar(source,loader,bucket,version)
    target=new_dir(output)
    try:
        dest=target/expected
        shutil.copyfile(source,dest)
        manifest={"format":1,"source_sha":revision,"loader":loader,"bucket":bucket,
                  "version":version,"minecraft_range":minecraft,"file":expected,
                  "size":dest.stat().st_size,"sha256":sha256(dest)}
        (target/"candidate.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n")
    except BaseException:
        shutil.rmtree(target)
        raise
    return manifest

def load_candidate(directory,revision):
    manifest_path=regular(directory/"candidate.json")
    require(manifest_path.stat().st_size<=8192,"Candidate manifest too large")
    doc=json.loads(manifest_path.read_text())
    require(isinstance(doc,dict) and doc.get("format")==1 and doc.get("source_sha")==revision,
            "Candidate source mismatch")
    loader,bucket,version=doc["loader"],doc["bucket"],doc["version"]
    expected=filename(loader,bucket,version)
    require(doc["file"]==expected and set(x.name for x in directory.iterdir())=={"candidate.json",expected},
            "Unexpected candidate directory contents")
    jar=regular(directory/expected)
    require(type(doc["size"]) is int and jar.stat().st_size==doc["size"]
            and sha256(jar)==doc["sha256"],"Candidate checksum mismatch")
    require(validate_jar(jar,loader,bucket,version)==doc["minecraft_range"],"Candidate metadata mismatch")
    return doc,jar

def bundle(source,output,revision):
    require(bool(SHA.fullmatch(revision)),"Expected full source SHA")
    source=Path(source)
    require(source.is_dir() and not source.is_symlink(),"Expected candidate root")
    records={}
    expected={(loader,bucket) for loader,buckets in LANES.items() for bucket in buckets}
    for path in source.iterdir():
        require(path.is_dir() and not path.is_symlink(),"Unexpected candidate input")
        doc,jar=load_candidate(path,revision)
        key=(doc["loader"],doc["bucket"])
        require(key not in records,"Duplicate build lane")
        records[key]=(doc,jar)
    require(set(records)==expected,"Missing or unexpected build lanes")
    versions={doc["version"] for doc,_ in records.values()}
    require(len(versions)==1,"Mixed mod versions")
    target=new_dir(output)
    try:
        entries=[]
        for key,(doc,jar) in sorted(records.items()):
            dest=target/jar.name
            require(not dest.exists(),"Duplicate production filename")
            shutil.copyfile(jar,dest)
            require(sha256(dest)==doc["sha256"],"Copied candidate checksum mismatch")
            entries.append(doc)
        (target/"SHA256SUMS").write_text("".join(doc["sha256"]+"  "+doc["file"]+"\n" for doc in entries))
        (target/"release-candidate.json").write_text(json.dumps(
            {"format":1,"source_sha":revision,"version":next(iter(versions)),
             "status":"development_candidate_not_public_release","files":entries},
            sort_keys=True,indent=2)+"\n")
        shutil.copyfile(ROOT/"LICENSE",target/"LICENSE")
        (target/"TESTING.txt").write_text(
            "Two Weeks Phase development candidate.\n"
            "Choose exactly one JAR for your Minecraft loader/version.\n"
            "Do not install every JAR together. A build passing CI is not proof of gameplay compatibility.\n"
            "Use disposable worlds and a trusted isolated backend; verify real two-client handoff and recovery.\n"
            "No paid license or cloud account is required for self-hosting.\n"
            "NOT AN OFFICIAL MINECRAFT SERVICE. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.\n")
    except BaseException:
        shutil.rmtree(target)
        raise
    return len(records)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("collect");p.add_argument("--loader",choices=LANES,required=True)
    p.add_argument("--bucket",required=True);p.add_argument("--build-dir",type=Path)
    p.add_argument("--output",type=Path,required=True);p.add_argument("--revision",required=True)
    p=sub.add_parser("bundle");p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True);p.add_argument("--revision",required=True)
    args=parser.parse_args()
    try:
        if args.action=="collect":
            collect(args.loader,args.bucket,args.revision,args.output,args.build_dir)
            print("Validated candidate JAR.")
        else:
            print("Bundled "+str(bundle(args.input,args.output,args.revision))+" validated JARs.")
    except (OSError,ValueError,TypeError,KeyError,StopIteration,zipfile.BadZipFile):
        parser.exit(1,"Candidate packaging refused invalid or incomplete inputs.\n")

if __name__=="__main__":
    main()
