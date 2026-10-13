"""Check the startup overlay against an exported original Manfath ZIP, without a database.

docker build --target ghost -t newsroom-legacy-privacy:check .
python3 tests/newsletter/check_legacy_theme_privacy.py /private/manfath-original.zip
"""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


with TemporaryDirectory(prefix='legacy-theme-privacy-') as temporary:
    content = Path(temporary)
    theme = content / 'themes/manfath-newsroom'
    with ZipFile(sys.argv[1]) as archive:
        assert all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in archive.namelist())
        archive.extractall(theme)
    before = hashes(theme)
    original = {str(p.relative_to(theme)): p.read_text() for p in theme.rglob('*.hbs')}
    validate = '''
const fs = require('fs');
const hbs = require('/var/lib/ghost/current/node_modules/handlebars');
const theme = '/var/lib/ghost/content/themes/manfath-newsroom';
function compile(dir) {
    for (const e of fs.readdirSync(dir, {withFileTypes:true})) {
        const p = dir + '/' + e.name;
        if (e.isDirectory()) compile(p);
        else if (p.endsWith('.hbs')) hbs.precompile(fs.readFileSync(p, 'utf8'));
    }
}
compile(theme);
require('/var/lib/ghost/current/node_modules/gscan').check(theme, {checkVersion:'v6'})
    .then(({results}) => {
        if (Object.keys(results.fail).length) throw new Error(Object.keys(results.fail).join(', '));
        console.log('PASS: actual legacy templates compile; GScan ' + results.pass.length + ' rules');
    }).catch(e => {console.error(e.message); process.exitCode = 1;});
'''
    command = ['docker', 'run', '--rm', '-v', str(content) + ':/var/lib/ghost/content',
               'newsroom-legacy-privacy:check', 'node', '-e', validate]
    subprocess.run(command, check=True)
    after = hashes(theme)
    added = set(after) - set(before)
    assert added == {'partials/newsroom-privacy-v1-body-class.hbs', 'partials/newsroom-privacy-v1-post-class.hbs'}
    for name, digest in before.items():
        if name.endswith('.hbs'):
            expected = re.sub(r'{{\s*(post_class|body_class)\s*}}',
                lambda m: '{{> "newsroom-privacy-v1-' + ('post' if m[1] == 'post_class' else 'body') + '-class"}}', original[name])
            assert (theme / name).read_text() == expected, name
        else:
            assert after[name] == digest, name
    assert sum(before[n] != after[n] for n in before) == 5
    subprocess.run(command, check=True)
    assert hashes(theme) == after, 'Second startup must be byte-idempotent'
    print('PASS: exactly five helper-only edits, two partials; all original CSS/fonts/assets/package/provenance unchanged; second startup byte-idempotent')
