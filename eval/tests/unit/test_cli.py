from forge_eval.cli import allowed_environment


def test_only_allowlisted_variables_reach_the_agent():
    environ = {
        "PATH": "/bin",
        "HOME": "/root",
        "HTTPS_PROXY": "http://proxy",
        "NODE_EXTRA_CA_CERTS": "/ca.crt",
        "ANTHROPIC_API_KEY": "key",
        "CLAUDECODE": "1",
        "CLAUDE_EFFORT": "high",
        "CLAUDE_AUTO_BACKGROUND_TASKS": "true",
        "CLAUDE_CODE_SESSION_ID": "abc",
        "ANTHROPIC_BASE_URL": "https://example",
    }
    assert allowed_environment(environ) == {
        "PATH": "/bin",
        "HOME": "/root",
        "HTTPS_PROXY": "http://proxy",
        "NODE_EXTRA_CA_CERTS": "/ca.crt",
        "ANTHROPIC_API_KEY": "key",
    }
