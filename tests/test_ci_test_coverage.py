"""Every top-level test file must run in CI (catalog#191)."""

from pathlib import Path
import shlex

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_every_test_file_runs_in_ci():
    config = yaml.safe_load((ROOT / '.gitlab-ci.yml').read_text())
    covered = set()
    for name, job in config.items():
        if name.startswith('.') or not isinstance(job, dict) or job.get('when') == 'manual':
            continue
        for command in job.get('script', []):
            tokens = shlex.split(command)
            # Count only full-file invocations, not filtered pytest selections.
            if ('pytest' in tokens and tokens.index('pytest') >= 2
                    and tokens[tokens.index('pytest') - 1] == '-m'
                    and Path(tokens[tokens.index('pytest') - 2]).name.startswith('python')):
                if any(token in ('-k', '-m', '--ignore', '--ignore-glob') for token in tokens[tokens.index('pytest') + 1:]):
                    continue
                covered.update(token for token in tokens if token.startswith('tests/test_') and token.endswith('.py'))
            elif len(tokens) == 2 and tokens[0] in ('python', 'python3') and tokens[1].startswith('tests/test_'):
                covered.add(tokens[1])
    tests = {path.relative_to(ROOT).as_posix() for path in (ROOT / 'tests').glob('test_*.py')}
    assert not (tests - covered), f"No CI job runs: {sorted(tests - covered)}"
