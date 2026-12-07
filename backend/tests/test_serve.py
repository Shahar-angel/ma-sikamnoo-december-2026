import serve


def test_hosts_take_the_railway_domain_and_the_list(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "a.example, b.example")
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "app.up.railway.app")
    assert serve.hosts() == ["a.example", "b.example", "app.up.railway.app", "healthcheck.railway.app"]


def test_missing_settings_refuse_to_start(monkeypatch, capsys):
    for k in serve.REQUIRED:
        monkeypatch.delenv(k, raising=False)
    assert serve.main() == 2 and "SUPABASE_URL" in capsys.readouterr().out
