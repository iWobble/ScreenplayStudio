"""The secret check (v246): captured output and typed commands are looked at for secret-shaped text before they are attached or drawn.

Every secret-shaped value below is made up in the test (and written in two halves where a scanner would take it for a real one); none is a real credential."""

import pytest
from storyrender import secret_check as S

def J(*parts: str) -> str:
    """The parts joined: a secret-shaped text is written in pieces, so no whole credential-shaped literal sits in this source (a scanner would take it for one)."""
    return "".join(parts)


KEY = J("-----BEGIN ", "RSA PRIVATE KEY-----")
AWS = J("AK", "IA", "ABCDEFGHIJKLMNOP")
JWT = J("ey", "JhbGciOiJIUzI1NiJ9.", "ey", "JzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl")
BASE64 = "dGhpcyBpcyBub3QgYSByZWFsIHNlY3JldCB2YWx1ZQ" + "Zk9y1"  # 45 characters of mixed case and digits
HEX = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"  # 64 hex characters


def kinds(text: str, words=()) -> list[str]:
    return [f.kind for f in S.scan(text, words)]


# --- what is refused ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (J(KEY, "\nMIIEowIBAAKCAQEA\n-----END RSA PRIV", "ATE KEY-----"), "a private key"),
        (J("-----BEGIN ", "OPENSSH PRIVATE KEY-----"), "a private key"),
        (J("-----BEGIN ", "PGP PRIVATE KEY BLOCK-----"), "a private key"),
        (J("Authorization: ", "Basic dXNlcjpwYXNz"), "an Authorization header value"),
        (J('curl -H "Authorization: ', "Bearer ", 'abcdef123456" https://x.test/'), "an Authorization header value"),
        (J("authorization=", "Token 0123456789abcdef"), "an Authorization header value"),
        (J("sent bearer ", "abcdefgh12345678 to the server"), "a bearer token"),
        (f"id_token: {JWT}", "a JWT-style token (eyJ...)"),
        (J("password=", "hunter22"), "a value after password, token, secret or api key"),
        (J('{"password": ', '"hunter22"}'), "a value after password, token, secret or api key"),
        (J("--token=", "abc123def456"), "a value after password, token, secret or api key"),
        (J("secret: ", "s3cr3t-value"), "a value after password, token, secret or api key"),
        (J("export API_KEY=", "'abcd1234'"), "a value after password, token, secret or api key"),
        (J("api-key = ", "abcd1234"), "a value after password, token, secret or api key"),
        (J("aws_access_key_id = ", AWS), "a cloud access key (AWS or Google)"),
        (J("key AI", "za", "SyA-1234567890abcdefghijklmnopqrstu"), "a cloud access key (AWS or Google)"),
        (f"checksum {HEX}", "a long hex or base64 string (32 or more characters)"),
        (J("token ", HEX[:40]), "a long hex or base64 string (32 or more characters)"),  # 40 hex characters is a commit id only after the words that say so
        (J("wJalrXUtnFEMI/K7MDENG/", "bPxRfiCYEXAMPLEKEY"), "a long hex or base64 string (32 or more characters)"),  # an AWS-style secret key: slashes inside it do not make it a path
        ("Revision: " + HEX, "a long hex or base64 string (32 or more characters)"),  # only a commit id (40) is let through after revision, not a 64-character run
        (f"data: {BASE64}", "a long hex or base64 string (32 or more characters)"),
        ("a" * 31 + "0123456789abcdef", "a long hex or base64 string (32 or more characters)"),  # (hex-looking letters and digits, 47 characters)
    ],
)
def test_each_secret_shape_is_found_and_named_by_kind(text, kind):
    assert kind in kinds(text)


def test_a_finding_says_the_line_and_the_kind_and_never_the_text():
    text = J("NAME  READY\nweb-1  1/1\ntoken=", "x1y2z3w4v5", "\nlast line\n", AWS, "\n")
    found = S.scan(text)
    assert [(f.line, f.kind) for f in found] == [(3, "a value after password, token, secret or api key"), (5, "a cloud access key (AWS or Google)")]
    message = S.refusal("“pods.txt”", found)
    assert message == "“pods.txt”: looks like it holds a value after password, token, secret or api key on line 3; a cloud access key (AWS or Google) on line 5"
    for value in ("x1y2z3w4v5", AWS):
        assert value not in message and value not in repr(found)


def test_a_command_is_one_line_and_its_message_leaves_the_line_out():
    command = J("curl -u admin", ":pw -H 'Authorization: ", "Bearer ", "q" * 20, "' x.test")
    (message,) = S.check({"the command of beat 02 (step 3)": command}, one_line=["the command of beat 02 (step 3)"])
    assert message == "the command of beat 02 (step 3): looks like it holds an Authorization header value; a bearer token"
    assert "q" * 20 not in message


def test_a_private_key_is_one_finding_on_the_line_that_opens_it():
    assert [(f.line, f.kind) for f in S.scan(f"first\n{KEY}\nMIIEvQIBADANBgkq\n-----END PRIVATE KEY-----\n")] == [(2, "a private key")]


def test_many_findings_name_the_first_few_and_count_the_rest():
    found = S.scan("\n".join(J("password=", f"hunter{n}22") for n in range(9)))
    message = S.refusal("“x.txt”", found)
    assert message.count("on line") == S.MAX_LISTED and message.endswith(f"and {9 - S.MAX_LISTED} more")


# --- what is let through --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "NAME                               READY   STATUS    RESTARTS   AGE",
        "nginx-deployment-66b6c48dd5-8k2lp   1/1     Running   0          3d4h",  # a pod name, 33 characters with hyphens, lower case and digits
        "i-0abc123def4567890   running   t3.medium",  # an instance id
        "123e4567-e89b-12d3-a456-426614174000",  # a UUID
        "abcdef0123456789abcdef012345678",  # 31 hex characters
        "/usr/local/lib/python3/site-packages/some/very/long/path/to/file0",  # a long path, lower case
        "Image ID:  docker.io/library/nginx@sha256:" + HEX,  # a digest, named as one
        "    Container ID:  containerd://" + HEX,
        "commit " + HEX[:40],
        "Revision:  " + HEX[:40],  # what a GitOps status prints
        "Sync Revision: " + HEX[:40],
        "revision=" + HEX[:40],
        "git checkout " + HEX[:40],
        "/Users/Admin/Projects/MyApp2/build",  # a path with upper case and a digit in it
        "cd /opt/MyApp2Service/Releases20240101/Current/bin/Start",
        "Image: registry.example.test/Team/MyApp2:1.2.3@sha256:" + HEX,
        "Token:  <none>",
        "SecretName:  db-credentials",
        "Mountable secrets:  default-token-abcde",
        "Tokens:  default-token-abcde",
        "password=********",
        "password=<redacted>",
        'secret: "REDACTED"',
        "token=${TOKEN}",
        "export TOKEN=$(vault read -field=token secret/app)",
        "api_key=null",
        "Authorization: ****",
        'curl -H "Authorization: Bearer $TOKEN" https://x.test/',
        "Access-Control-Allow-Headers: Authorization, Content-Type",
        "kubectl get secret db-credentials -o yaml",
        "kubectl get pods -n demo | grep Running",
        "200",
        "",
    ],
)
def test_ordinary_command_output_is_not_flagged(text):
    assert S.scan(text) == []


def test_the_sample_style_outputs_of_the_terminal_package_pass():
    describe = (
        "Name:         web-5d59d67564-xk2lp\nNamespace:    demo\nNode:         worker-2/10.0.0.12\nStatus:       Running\nIP:           10.244.1.7\n"
        "Containers:\n  web:\n    Container ID:   containerd://" + HEX + "\n    Image:          nginx:1.27\n    Image ID:       docker.io/library/nginx@sha256:" + HEX + "\n"
        "    Port:           80/TCP\nVolumes:\n  creds:\n    Type:        Secret (a volume populated by a Secret)\n    SecretName:  db-credentials\n"
    )
    assert S.scan(describe) == []


# --- words the story refuses ----------------------------------------------------------------------------------------------------------


def test_a_word_on_the_story_list_is_refused_wherever_it_stands_in_any_case_and_never_named():
    story = {"mask_words": "corp.example.test\nacme-internal, Project Falcon\n\n"}
    words = S.words_of(story)
    assert words == ["corp.example.test", "acme-internal", "Project Falcon"]
    text = "ok line\nconnecting to db1.CORP.example.test:5432\nproject falcon is up"
    assert [(f.line, f.kind) for f in S.scan(text, words)] == [(2, "a word on this story's Mask words list"), (3, "a word on this story's Mask words list")]
    message = S.refusal("“x.txt”", S.scan(text, words))
    assert "corp" not in message.lower() and "falcon" not in message.lower()
    assert S.scan(text) == []  # no list, no such check: internal-looking names are the story's to name


def test_no_words_and_blank_words_refuse_nothing():
    assert S.words_of({}) == [] and S.words_of({"mask_words": " , \n "}) == []
    assert S.scan("anything at all", [" ", ""]) == []


def test_check_gives_one_message_for_each_text_that_fails_in_the_order_given():
    texts = {"“a.txt”": "fine", "“b.txt”": J("password=", "hunter22"), "“c.txt”": J(AWS, "\nok")}
    assert S.check(texts) == [
        "“b.txt”: looks like it holds a value after password, token, secret or api key on line 1",
        "“c.txt”: looks like it holds a cloud access key (AWS or Google) on line 1",
    ]
    assert S.check({"“a.txt”": "fine"}) == []
