"""비밀 값 식의 시험. 진짜 값처럼 보이는 글은 이 파일의 커밋이 막히지 않게 나눠 적는다."""
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secret_patterns import secret_kind  # noqa: E402

PW = 'hunter2' + 'xyz'
JWT = 'eyJ' + 'hbGciOiJIUzI1NiJ9.' + 'eyJ' + 'zdWIiOiIxMjM0NTY3ODkwIn0.' + 'dozjgNryP4J3jVmNHl0w5N'
RANDOM = 'wJalrXUtnFEMI9K7MDENG' + 'bPxRfiCYzz81kQ'


class SecretKind(unittest.TestCase):
    def kinds(self, want, *lines):
        for line in lines:
            with self.subTest(line):
                self.assertEqual(secret_kind(line), want)

    def test_named_values(self):
        self.kinds('비밀번호·토큰류 값',
                   f'DB_PASSWORD={PW}', f'export DB_PASSWORD="{PW}"', f'- DB_PASSWORD={PW}', f'ENV DB_PASSWORD={PW}',
                   f'AWS_SECRET_ACCESS_KEY={RANDOM}', f'aws_secret_access_key = {RANDOM}',
                   f'"password": "{PW}"', f"'password' => '{PW}'", f'{{"user":"a","password":"{PW}"}}',
                   f'password = "{PW}"', 'clientSecret: "' + f'{RANDOM}"', 'API_KEY = "' + f'{RANDOM}"',
                   'password: "correct-horse-' + 'battery"', 'password: ' + 'correcthorse' + 'batterystaple',
                   'db.password=' + 'abcdefgh' * 3)

    def test_secret_that_starts_with_a_slash(self):
        self.kinds('비밀번호·토큰류 값',
                   'AWS_SECRET_ACCESS_KEY=/' + RANDOM, 'api_key = "' + f'/{RANDOM[:20]}/{RANDOM[20:]}"', 'DB_PASSWORD="' + '/x7Gk3Qz9"',
                   'SECRET_KEY=/K7MD' + 'ENGx/bPx9Rfi/CYz81kQ')

    def test_tokens(self):
        self.kinds('토큰', *(f'x {head}{"a1B2" * 9}' for head in ('ghp_', 'gho_', 'ghs_', 'npm_', 'hf_')),
                   f'token: {JWT}', f'token={JWT}', f'Authorization: Bearer {JWT}', f'"{JWT}"',
                   'x github_pat_' + '11ABCDEFG0' * 3, 'x sk-ant-api03-' + 'a1B2' * 9, 'x AKIA' + 'Z7Q2' * 4)

    def test_private_key_and_ip(self):
        self.kinds('개인 키', '-----BEGIN RSA ' + 'PRIVATE KEY-----', '-----BEGIN ' + 'PRIVATE KEY-----')
        self.kinds('내부 IP', 'host = 192.168.' + '0.12', 'http://10.0.' + '3.4:8080/x', '172.16.' + '0.1')

    def test_empty_placeholder_and_lookup_pass(self):
        self.kinds(None,
                   'DB_PASSWORD=', 'DB_PASSWORD=""', 'DB_PASSWORD=<your-password>', 'DB_PASSWORD=' + 'change-me-please',
                   'DB_PASSWORD=$DB_PASSWORD', 'DB_PASSWORD="${DB_PASSWORD}"', 'DB_PASSWORD=${{ secrets.DB_PASSWORD }}',
                   'password: ' + '"your_password_here"', '"password": "********"', '"password": "password"',
                   'password = os.environ["DB_PASSWORD"]', 'const token = process.env.GITHUB_TOKEN_VALUE',
                   'api_key = "OPENAI_API_KEY"', 'x sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx')

    def test_value_that_is_not_the_secret_passes(self):
        self.kinds(None,
                   # 이름을 그대로 옮긴 값
                   'CSRF_TOKEN = "csrftoken"', '"reset_password": "resetPassword"', 'INVALID_TOKEN = "invalid_token"',
                   # 경로
                   'RESET_PASSWORD = ' + '"/users/reset-password"', 'password: "/api/v1/users/{id}/resetPassword"',
                   'DB_PASSWORD=' + '/run/secrets/db_password_1', 'API_KEY="~/.config/app/key2"',
                   # 이름이 파일·개수·이름·주소로 끝난다
                   'PASSWORD_FILE=/run/secrets/db_password_1', 'PASSWORD_FILE=C:' + '\\secrets1', 'TOKEN_COUNT=123456789',
                   'CSRF_TOKEN_NAME=csrftoken', 'TOKEN_URL=https://auth.test/oauth2', 'REFRESH_TOKEN_TTL=1209600000')
        self.kinds('비밀번호·토큰류 값', f'DB_PASSWORD_PROD={PW}', f'TOKEN_NAME_KEY={PW}', f'TOKEN_URL=https://me:{PW}@auth.test/x', f'MY_PASSWORD="my{PW}"')

    def test_long_lines_are_fast(self):
        started = time.monotonic()
        for line in ('a1_b2-' * 100000, 'a_' * 100000 + ' x password="' + 'abcdefgh1"', 'password="' + '/a' * 50000 + '!"',
                     'eyJ' + 'a' * 200000, ('token = "' + 'a/' * 20 + '" ') * 3000):
            secret_kind(line)
        self.assertLess(time.monotonic() - started, 4)

    def test_code_and_versions_pass(self):
        self.kinds(None,
                   'version = "10.2.1"', '"typescript": "10.12.3"', 'v10.0.1.2.3',
                   'token = ' + 'parseAuthorizationHeader(request)', 'return token === SyntaxKind.OpenBraceToken',
                   'String token = ' + 'jwtTokenProvider.createToken(user);', 'this.password = ' + 'passwordEncoderResult;',
                   'password: passwordEncoder.encode(raw)', 'secret: this.configService.secret', 'eyJhbGci.config.json',
                   'password: ' + 'normalizedpassword',
                   '$secret = [regex]::Match($a, "x")', 'accessToken = "access-token-one"', 'AKIAsomething',
                   'const tokens = {', 'password: String')


if __name__ == '__main__':
    unittest.main()
