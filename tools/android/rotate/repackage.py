#!/usr/bin/env python3
"""Build a locally signed Rotate update from the official FullDex 1.8.0 APK."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile


UPSTREAM_SHA256 = 'cb4c23d207a5a5f38e524b8d96b46dcb15fcfb2b70ed6b9b2bbacf3e6dd09e34'
APP = 'io.github.mamesj.pokemonds'
ROTATE = APP + '.launchertest'
A = '{http://schemas.android.com/apk/res/android}'
PACKAGE_PATH = 'io/github/mamesj/pokemonds'
HELPER = 'L' + PACKAGE_PATH + '/DirectRomLinks;'


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Expected exactly one occurrence of {old!r}')
    return source.replace(old, new, 1)


def patch_manifest(path):
    ET.register_namespace('android', A[1:-1])
    manifest = ET.parse(path)
    root = manifest.getroot()
    if root.get('package') != APP:
        raise ValueError('Unexpected upstream package')
    root.set('package', ROTATE)
    app = root.find('application')
    app.set(A + 'label', 'FullDex Rotate Test')
    for component in app:
        name = component.get(A + 'name', '')
        if name.startswith('.'):
            component.set(A + 'name', APP + name)
        if name == '.GameActivity':
            component.set(A + 'label', 'FullDex Rotate Test')
            # Keep explicit shortcuts without taking file-open defaults from the stock app.
            for intent in component.findall('intent-filter'):
                if any(a.get(A + 'name') == 'android.intent.action.VIEW' for a in intent.findall('action')):
                    component.remove(intent)
    manifest.write(path, encoding='utf-8', xml_declaration=True)


def patch_code(smali):
    activity = smali / PACKAGE_PATH / 'GameActivity.smali'
    code = activity.read_text(encoding='utf-8')
    if not re.search(r'if-nez (\S+), (:\S+)\s+invoke-static \{v1\}, Lorg/libsdl/app/SDLActivity;->setWindowStyle\(Z\)V', code):
        raise ValueError('The upstream fullscreen startup fix is missing')
    on_create = '    invoke-super {p0, p1}, Lorg/libsdl/app/SDLActivity;->onCreate(Landroid/os/Bundle;)V'
    prepare = f'    invoke-static {{p0}}, {HELPER}->prepare(Landroid/content/Context;)V'
    activity.write_text(replace_once(code, on_create, prepare + '\n\n' + on_create), encoding='utf-8')

    oras = smali / 'io/github/mamesj/omeganx/Oras.smali'
    code = oras.read_text(encoding='utf-8')
    start = code.index('.method public static folder(Landroid/content/Context;Ljava/lang/String;)Ljava/io/File;')
    end = code.index('.end method', start)
    method = code[start:end]
    method = replace_once(method, '    .locals 3', '    .locals 4\n\n    move-object v3, p1')
    route = f'    invoke-static {{v3, p0}}, {HELPER}->gameFolder(Ljava/lang/String;Ljava/io/File;)Ljava/io/File;'
    method = replace_once(method, '    return-object p0', route + '\n\n    move-result-object p0\n\n    return-object p0')
    oras.write_text(code[:start] + method + code[end:], encoding='utf-8')


def build(args, work):
    java, javac = (args.jdk / 'bin' / name for name in ('java' + args.exe, 'javac' + args.exe))
    zipalign, apksigner = args.build_tools / ('zipalign' + args.exe), args.build_tools / 'lib/apksigner.jar'
    decoded, framework = work / 'decoded', work / 'framework'
    run(java, '-jar', args.apktool, 'd', '-p', framework, '-o', decoded, args.upstream)
    patch_manifest(decoded / 'AndroidManifest.xml')

    classes, dex = work / 'classes', work / 'dex'
    classes.mkdir()
    dex.mkdir()
    run(javac, '-encoding', 'UTF-8', '--release', '8', '-cp', args.android_jar,
        '-d', classes, Path(__file__).with_name('DirectRomLinks.java'))
    run(java, '-cp', args.build_tools / 'lib/d8.jar', 'com.android.tools.r8.D8', '--min-api', '24',
        '--lib', args.android_jar, '--output', dex, classes / PACKAGE_PATH / 'DirectRomLinks.class')
    helper_apk = work / 'helper.apk'
    with zipfile.ZipFile(helper_apk, 'w') as helper:
        helper.write(dex / 'classes.dex', 'classes.dex')
        with zipfile.ZipFile(args.upstream) as upstream:
            helper.writestr('AndroidManifest.xml', upstream.read('AndroidManifest.xml'))
    helper_dir = work / 'helper'
    run(java, '-jar', args.apktool, 'd', '-r', '-o', helper_dir, helper_apk)
    smali = decoded / 'smali'
    name = PACKAGE_PATH + '/DirectRomLinks.smali'
    if (smali / name).exists():
        raise ValueError('Refusing to overwrite an upstream DirectRomLinks class')
    shutil.copyfile(helper_dir / 'smali' / name, smali / name)
    patch_code(smali)

    rebuilt, unsigned, aligned = (work / n for n in ('rebuilt.apk', 'unsigned.apk', 'aligned.apk'))
    run(java, '-jar', args.apktool, 'b', '-p', framework, '-o', rebuilt, decoded)
    changed = {'AndroidManifest.xml', 'classes.dex'}
    with zipfile.ZipFile(args.upstream) as upstream, zipfile.ZipFile(rebuilt) as edits, zipfile.ZipFile(unsigned, 'w') as out:
        for info in upstream.infolist():
            name = info.filename
            if not name.startswith('META-INF/'):
                out.writestr(name, (edits if name in changed else upstream).read(name), info.compress_type)
    run(zipalign, '-f', '-p', '4', unsigned, aligned)
    candidate = work / 'candidate.apk'
    run(java, '-jar', apksigner, 'sign', '--v4-signing-enabled', 'false', '--ks', args.keystore,
        '--ks-key-alias', args.alias, '--ks-pass', 'env:ROTATE_KEYSTORE_PASSWORD', '--out', candidate, aligned)

    def cert(apk):
        output = subprocess.check_output([str(java), '-jar', str(apksigner), 'verify', '--print-certs', str(apk)], text=True)
        return re.findall(r'certificate SHA-256 digest: ([a-f0-9]+)', output)

    before = cert(args.previous)
    if not before or cert(candidate) != before:
        raise ValueError('Candidate signer does not match the installed Rotate APK')
    with zipfile.ZipFile(args.upstream) as upstream, zipfile.ZipFile(candidate) as actual:
        keep = {n for n in upstream.namelist() if n not in changed and not n.startswith('META-INF/')}
        if not all(upstream.read(n) == actual.read(n) for n in keep):
            raise ValueError('Unmodified APK payload differs from the upstream release')
    with args.output.open('xb') as out, candidate.open('rb') as source:
        shutil.copyfileobj(source, out)
    print(f'Preserved native libraries and assets; signer matches installed APK: {args.output}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('upstream', 'previous', 'apktool', 'jdk', 'build-tools', 'android-jar', 'keystore', 'output'):
        parser.add_argument('--' + name, required=True, type=lambda p: Path(p).resolve())
    parser.add_argument('--alias', required=True)
    args = parser.parse_args()
    args.exe = '.exe' if os.name == 'nt' else ''
    if args.output.exists() or not os.environ.get('ROTATE_KEYSTORE_PASSWORD'):
        parser.error('Use a new output path and set ROTATE_KEYSTORE_PASSWORD without logging it')
    if hashlib.sha256(args.upstream.read_bytes()).hexdigest() != UPSTREAM_SHA256:
        parser.error('Upstream APK is not the official pinned FullDex 1.8.0 release')
    with tempfile.TemporaryDirectory(prefix='fulldex-rotate-') as tmp:
        build(args, Path(tmp))


if __name__ == '__main__':
    main()