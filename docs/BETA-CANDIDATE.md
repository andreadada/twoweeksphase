# Development candidate for closed testing

No public release is created automatically. The main validation workflow has
a manual opt-in `package_candidate` input. Use Actions → Two Weeks Phase
validation → Run workflow → main → package_candidate. It rebuilds the exact
selected commit with the 13 configured loader/version lanes and executes the
normal checks. A successful candidate-bundle job produces one temporary
Actions artifact with 13 production JARs, license, manifest and SHA256SUMS.

Do not install all JARs together. Select only your matching loader and
Minecraft version bucket. These builds are for testing, not a declaration
that every runtime combination has been exercised in real Minecraft.

The workflow checks the exact production filename, metadata identity,
version, runtime mixin files, ZIP integrity and excludes development helper
classes. The aggregate refuses missing/duplicate lanes, mixed source SHA,
mixed mod version and checksum mismatch. The report is not a signature.
The temporary lane artifacts expire after one day; the bundle after seven.
Packaging is OFF for ordinary pushes and PRs to avoid consuming artifact
quota. If your account has exhausted artifact storage, use local builds.

## Local collection, no GitHub artifact quota

From the repository root, build a matching lane using the existing Gradle
wrapper and the corresponding JDK. Example Forge 1.20.1 with JDK 21:

```sh
(cd packages/fabric/forge && bash gradlew --no-daemon -PsharedworldMcBucket=1.20.1 -PsharedworldSkipDevHelperRuntime=true build -x test)
mkdir -p /tmp/twp-candidates
python3 scripts/operations/release_candidate.py collect \
  --loader forge --bucket 1.20.1 --revision "$(git rev-parse HEAD)" \
  --output /tmp/twp-candidates/forge-1.20.1
```

Repeat for the exact matrix in .github/workflows/validate.yml, using JDK 25
for Fabric 26.x and JDK 21 for the other lanes. Use a clean checkout and build
each lane before collecting it. Once all 13 directories exist:

```sh
python3 scripts/operations/release_candidate.py bundle \
  --input /tmp/twp-candidates --output /tmp/twp-beta-bundle \
  --revision "$(git rev-parse HEAD)"
(cd /tmp/twp-beta-bundle && sha256sum -c SHA256SUMS)
```

A locally supplied SHA is a label, not a proof of a clean build. CI derives
the SHA from the checked-out revision. Never publish until real two-client
acceptance, compatibility, security and distribution policy are reviewed.
