# Dokku + GitHub Actions (self-hosted runner) CI/CD Ödevi

`main` dalına yapılan her push, **VM içinde çalışan self-hosted GitHub Actions runner** tarafından alınır ve küçük bir demo uygulama aynı VM'deki **Dokku**'ya deploy edilir.

```
git push (main) ──► GitHub Actions ──► self-hosted runner (VM, gh-runner kullanıcısı)
                                            │  git push dokku@localhost:demo
                                            ▼
                                       Dokku (Dockerfile build → container → nginx)
                                            │
                       Mac: curl http://demo.localhost:8088  ◄── Lima port yönlendirme (VM:80 → Mac:8088)
```

| Bileşen | Seçim |
|---|---|
| Host | macOS, Apple Silicon (arm64) |
| VM | [Lima](https://lima-vm.io) 2.3.1, `vmType: vz` (Apple Virtualization.framework) |
| İşletim sistemi | Ubuntu 24.04.5 LTS, **aarch64**, 2 CPU, 2 GiB RAM (+2 GiB swap), 15 GiB disk |
| PaaS | Dokku **v0.38.34** (Docker 29.10.2, arm64) |
| CI/CD | GitHub Actions, self-hosted runner **2.339.1** (linux-arm64) |
| Uygulama | Python 3.12 standart kütüphanesiyle yazılmış küçük HTTP servisi (Dockerfile ile build) |

> **Neden Lima?** Homebrew ile `sudo` gerektirmeden kurulabiliyor, Apple'ın yerel hipervizörünü (vz) kullanıyor ve VM tanımı bir YAML dosyasıyla tekrar üretilebiliyor ([vm/dokku-vm.yaml](vm/dokku-vm.yaml)).
>
> **Dokku arm64'ü destekliyor mu?** Evet. Dokku resmi olarak amd64 ve arm64'ü destekliyor; kurulum scripti arm64 Ubuntu'da sorunsuz çalıştı. Herokuish buildpack'leri arm64'te sınırlı olduğu için uygulama **Dockerfile builder** ile build ediliyor.

## Repo yapısı

```
.
├── app/server.py               # demo uygulama (/, /version, /health)
├── Dockerfile                  # python:3.12-alpine, root olmayan kullanıcı
├── app.json                    # Dokku healthcheck (/health)
├── .github/workflows/deploy.yml# runs-on: self-hosted → Dokku deploy + smoke test
├── vm/dokku-vm.yaml            # Lima VM tanımı
└── docs/screenshots/           # ekran görüntüleri
```

---

## 1) VM oluşturma (Lima)

```bash
brew install lima
limactl create --name=dokku --tty=false vm/dokku-vm.yaml
limactl start dokku
```

[vm/dokku-vm.yaml](vm/dokku-vm.yaml): Ubuntu 24.04, 2 CPU, 2 GiB RAM, Mac dizinleri VM'e bağlanmıyor. Yalnızca VM'deki **80** portu Mac'te **127.0.0.1:8088**'e yönlendiriliyor.

RAM kısıtlı olduğu için şablonla gelen rootless containerd/buildkit kapatıldı ve 2 GiB swap eklendi:

```bash
limactl shell dokku -- bash -c '
  systemctl --user disable --now containerd default-buildkit stargz-snapshotter
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile && sudo swapon /swapfile
  echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab'
```

Gerçek çıktı:

```
$ limactl list dokku
NAME     STATUS     SSH                VMTYPE    ARCH       CPUS    MEMORY    DISK     DIR
dokku    Running    127.0.0.1:55483    vz        aarch64    2       2GiB      15GiB    ~/.lima/dokku

$ limactl shell dokku -- bash -c 'lsb_release -ds; uname -m'
Ubuntu 24.04.5 LTS
aarch64
```

## 2) Dokku kurulumu

```bash
limactl shell dokku
# VM içinde:
wget -NP . https://dokku.com/install/v0.38.34/bootstrap.sh
sudo DOKKU_TAG=v0.38.34 bash bootstrap.sh
```

Uygulamayı oluşturma ve yapılandırma:

```bash
sudo dokku apps:create demo
sudo dokku domains:set demo demo.localhost      # *.localhost her zaman 127.0.0.1'e çözülür
sudo dokku git:set demo deploy-branch main       # varsayılan "master" yerine main
sudo dokku builder:set demo selected dockerfile
sudo dokku ports:set demo http:80:5000
```

Gerçek çıktı:

```
$ dokku version
dokku version 0.38.34
$ sudo docker version --format "docker {{.Server.Version}} {{.Server.Arch}}"
docker 29.10.2 arm64
$ sudo dokku apps:create demo
-----> Creating demo...
...
-----> Set demo.localhost for demo
=====> Setting deploy-branch to main
=====> Setting selected to dockerfile
```

## 3) CI/CD pipeline

### 3.1 gh-runner kullanıcısı ve SSH anahtarı

Runner, VM'de ayrı bir `gh-runner` kullanıcısıyla çalışıyor. Ödevde istenen komutla bu kullanıcı için SSH anahtarı oluşturulup Dokku'ya eklendi:

```bash
sudo useradd -m -s /bin/bash gh-runner
sudo -u gh-runner -H ssh-keygen -t ed25519 -f ~/.ssh/id_rsa -N ""   # gh-runner'ın HOME'unda
sudo -u gh-runner -H cat /home/gh-runner/.ssh/id_rsa.pub | sudo dokku ssh-keys:add gh-runner
```

> Not: Dosya adı `id_rsa` olsa da anahtar türü **ed25519**. Private key VM'den hiç çıkmaz ve repo'ya commit edilmez (bkz. `.gitignore`).

Gerçek çıktı:

```
$ sudo dokku ssh-keys:list
SHA256:GuqAcogMIGBcn/aumsXwmqGl6xCnI63oClUC4ypmK+E NAME="gh-runner" SSHCOMMAND_ALLOWED_KEYS="no-agent-forwarding,no-user-rc,no-X11-forwarding,no-port-forwarding"

$ sudo -u gh-runner -H ssh -i ~/.ssh/id_rsa dokku@localhost apps:list
=====> My Apps
demo
```

### 3.2 Self-hosted runner (VM içinde)

GitHub → repo → **Settings → Actions → Runners → New self-hosted runner** → *Linux / ARM64* adımları VM içinde `gh-runner` kullanıcısıyla uygulandı:

```bash
sudo -u gh-runner -H bash
mkdir ~/actions-runner && cd ~/actions-runner
curl -fsSLO https://github.com/actions/runner/releases/download/v2.339.1/actions-runner-linux-arm64-2.339.1.tar.gz
tar xzf actions-runner-linux-arm64-2.339.1.tar.gz
./config.sh --unattended --url https://github.com/gorkemxkurt/dokku-cicd-homework \
            --token <KAYIT_TOKENI> --name lima-dokku --labels dokku,arm64
exit
# systemd servisi olarak (gh-runner kullanıcısıyla) kur ve başlat:
cd /home/gh-runner/actions-runner
sudo ./svc.sh install gh-runner
sudo ./svc.sh start
```

Kayıt token'ı arayüzden kopyalanmak yerine `gh api -X POST repos/<owner>/<repo>/actions/runners/registration-token` ile alındı ve doğrudan `config.sh`'e stdin üzerinden aktarıldı. **Token hiçbir dosyaya yazılmadı.**

Gerçek çıktı:

```
$ journalctl -u actions.runner.gorkemxkurt-dokku-cicd-homework.lima-dokku
runsvc.sh: √ Connected to GitHub
runsvc.sh: Current runner version: '2.339.1'
runsvc.sh: Listening for Jobs

$ gh api repos/gorkemxkurt/dokku-cicd-homework/actions/runners --jq '.runners[]|{name,status,os,labels:[.labels[].name]}'
{"labels":["self-hosted","Linux","ARM64","dokku"],"name":"lima-dokku","os":"Linux","status":"online"}
```

### 3.3 Workflow ([.github/workflows/deploy.yml](.github/workflows/deploy.yml))

- `on: push: branches: [main]` (ve elle tetikleme için `workflow_dispatch`)
- `runs-on: self-hosted`
- `actions/checkout@v4` ile `fetch-depth: 0` (Dokku shallow push'u reddeder)
- `git push --force dokku@localhost:demo HEAD:refs/heads/main` (runner Dokku ile aynı VM'de)
- **Smoke test:** `curl http://demo.localhost/version` çıktısındaki `git_rev`, push edilen commit'in kısa SHA'sı olana kadar bekler; eşleşmezse job başarısız olur.

Uygulama, Dokku'nun deploy sırasında verdiği `GIT_REV` ortam değişkenini `/version` cevabında gösteriyor. Bu sayede yeni sürümün gerçekten yayında olduğu doğrulanabiliyor.

---

## 4) Uçtan uca doğrulama

**Run #1** (ilk push, `e41d34d`, v1.0.0): runner job'ı aldı, Dokku build/deploy etti, smoke test geçti.

```
Runner name: 'lima-dokku'
Machine name: 'lima-dokku'
remote: -----> Building demo from Dockerfile
remote:        Healthcheck succeeded name='web check'
remote:        All checks successful (web.1)
remote:        dokku-demo 1.0.0 listening on :5000
remote: =====> Application deployed:
remote:        http://demo.localhost
To localhost:demo
 * [new branch]      HEAD -> main
{"app": "dokku-demo", "version": "1.0.0", "git_rev": "e41d34d", "hostname": "ac385f8be070", "started_at": "2026-12-18T11:33:09+00:00"}
```

**Run #2**: `VERSION` 1.0.0 → 1.1.0 yapılıp `main`'e push edildi (`92aedea`):

```
$ curl -s http://demo.localhost:8088/version      # push'tan önce
{"app": "dokku-demo", "version": "1.0.0", "git_rev": "e41d34d", "hostname": "ac385f8be070", ...}

$ git commit -am "Bump demo app to 1.1.0" && git push

$ gh run list
completed  success  Bump demo app to 1.1.0                                         Deploy to Dokku  main  push  43s
completed  success  Demo app, Dockerfile, Lima VM config and Dokku deploy workflow Deploy to Dokku  main  push  53s

$ curl -s http://demo.localhost:8088/version      # push'tan sonra (Mac'ten)
{"app": "dokku-demo", "version": "1.1.0", "git_rev": "92aedea", "hostname": "6529f409666f", "started_at": "2026-12-18T11:33:54+00:00"}
```

Yeni container (`6529f409666f`) eskisinin (`ac385f8be070`) yerini aldı. Sürüm ve commit, push edilen değişikliğe karşılık geliyor.

### Ekran görüntüleri

GitHub Actions: iki push, iki başarılı deploy

![Actions runs](docs/screenshots/02-actions-runs.png)

Deploy job'ının adımları (self-hosted runner üzerinde)

![Deploy job](docs/screenshots/03-deploy-job.png)

Mac tarayıcısından uygulama: `http://demo.localhost:8088` → v1.1.0

![App](docs/screenshots/01-app-v1.1.0.png)

---

## Güvenlik notları

- **Public repo + self-hosted runner:** Fork'lardan açılan PR'lar runner'da kod çalıştırabilir. Bu workflow yalnızca `main`'e `push` ve `workflow_dispatch` ile tetikleniyor, `pull_request` tetikleyicisi yok. Ek olarak *Settings → Actions → General → "Require approval for all outside collaborators"* açık tutulmalı.
- Runner ayrı ve yetkisiz bir `gh-runner` kullanıcısıyla çalışıyor. Bu kullanıcı Dokku'ya yalnızca SSH anahtarıyla erişiyor (port/agent forwarding kapalı).
- Private key, runner kayıt token'ı ve `.runner` / `.credentials` dosyaları VM'de kalıyor, repo'ya girmiyor.

## Temizlik

```bash
# runner'ı repo'dan kaldır
limactl shell dokku -- sudo bash -c 'cd /home/gh-runner/actions-runner && ./svc.sh stop && ./svc.sh uninstall'
gh api -X POST repos/gorkemxkurt/dokku-cicd-homework/actions/runners/remove-token --jq .token \
  | limactl shell dokku -- sudo -u gh-runner -H bash -c 'read -r T; cd ~/actions-runner && ./config.sh remove --token "$T"'
# VM'i durdur / sil
limactl stop dokku
limactl delete dokku
```
