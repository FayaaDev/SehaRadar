"""Host entrypoint: deliberately unavailable until independently reviewed adapters exist.

Install only a reviewed COPY outside the bot workspace, root:root, 0755, with
root-owned parents. No service, socket, SSH key, sudo rule or listener is installed
by this implementation. Do not add shell/eval/subprocess fallbacks here.
"""
import json
import sys


def main():
    # Do not read SSH_ORIGINAL_COMMAND, stdin, approval files or model arguments.
    # Neither an authenticated bot key nor a fixture ticket authorizes production.
    print(json.dumps({'ok': False, 'error': 'execution_disabled',
                      'reason': 'Verified operator channel and isolated test/deployment policy not installed.'}))
    return 78


if __name__ == '__main__':
    sys.exit(main())
