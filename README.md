# Dokku + GitHub Actions (self-hosted runner) CI/CD Homework

Every push to the `main` branch is picked up by a **self-hosted GitHub Actions runner that runs inside a VM**. The runner deploys a small demo app to **Dokku** on the same VM.

```
git push (main) ──► GitHub Actions ──► self-hosted runner (VM, user gh-runner)
                                            │  git push dokku@localhost:demo
                                            ▼
                                       Dokku (Dockerfile build → container → nginx)
                                            │
                       Mac: curl http://demo.localhost:8088  ◄── Lima port forward (VM:80 → Mac:8088)
```

| Component | Choice |
|---|---|
| Host | macOS, Apple Silicon (arm64) |
| VM | [Lima](https://lima-vm.io) 2.3.1, `vmType: vz` (Apple Virtualization.framework) |
| Operating system | Ubuntu 24.04.5 LTS, **aarch64**, 2 CPUs, 2 GiB RAM (+2 GiB swap), 15 GiB disk |
| PaaS | Dokku **v0.38.34** (Docker 29.10.2, arm64) |
| CI/CD | GitHub Actions, self-hosted runner **2.339.1** (linux-arm64) |
| App | Small HTTP service written with the Python 3.12 standard library (built from a Dockerfile) |

> **Why Lima?** It installs with Homebrew without `sudo`, uses Apple's native hypervisor (vz), and the VM is defined in one YAML file, so it is easy to recreate ([vm/dokku-vm.yaml](vm/dokku-vm.yaml)).
>
> **Does Dokku support arm64?** Yes. Dokku officially supports amd64 and arm64, and the install script worked without problems on arm64 Ubuntu. Herokuish buildpacks have limited arm64 support, so the app is built with the **Dockerfile builder**.

## Repository layout

```
.
├── app/server.py               # demo app (/, /version, /health)
├── Dockerfile                  # python:3.12-alpine, non-root user
├── app.json                    # Dokku healthcheck (/health)
├── .github/workflows/deploy.yml# runs-on: self-hosted → Dokku deploy + smoke test
├── vm/dokku-vm.yaml            # Lima VM definition
└── docs/screenshots/           # screenshots
```

---

## 1) Create the VM (Lima)

```bash
brew install lima
limactl create --name=dokku --tty=false vm/dokku-vm.yaml
limactl start dokku
```

[vm/dokku-vm.yaml](vm/dokku-vm.yaml): Ubuntu 24.04, 2 CPUs, 2 GiB RAM, no Mac folders mounted into the VM. Only port **80** in the VM is forwarded, to **127.0.0.1:8088** on the Mac.

RAM is limited, so I turned off the rootless containerd/buildkit services that come with the template and added 2 GiB of swap:

```bash
limactl shell dokku -- bash -c '
  systemctl --user disable --now containerd default-buildkit stargz-snapshotter
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile && sudo swapon /swapfile
  echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab'
```

Real output:

```
$ limactl list dokku
NAME     STATUS     SSH                VMTYPE    ARCH       CPUS    MEMORY    DISK     DIR
dokku    Running    127.0.0.1:55483    vz        aarch64    2       2GiB      15GiB    ~/.lima/dokku

$ limactl shell dokku -- bash -c 'lsb_release -ds; uname -m'
Ubuntu 24.04.5 LTS
aarch64
```

## 2) Install Dokku

```bash
limactl shell dokku
# inside the VM:
wget -NP . https://dokku.com/install/v0.38.34/bootstrap.sh
sudo DOKKU_TAG=v0.38.34 bash bootstrap.sh
```

Create and configure the app:

```bash
sudo dokku apps:create demo
sudo dokku domains:set demo demo.localhost      # *.localhost always resolves to 127.0.0.1
sudo dokku git:set demo deploy-branch main       # main instead of the default "master"
sudo dokku builder:set demo selected dockerfile
sudo dokku ports:set demo http:80:5000
```

Real output:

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

### 3.1 gh-runner user and SSH key

The runner runs in the VM as a separate `gh-runner` user. I created an SSH key for this user with the command from the assignment and added it to Dokku:

```bash
sudo useradd -m -s /bin/bash gh-runner
sudo -u gh-runner -H ssh-keygen -t ed25519 -f ~/.ssh/id_rsa -N ""   # in gh-runner's HOME
sudo -u gh-runner -H cat /home/gh-runner/.ssh/id_rsa.pub | sudo dokku ssh-keys:add gh-runner
```

> Note: the file is named `id_rsa`, but the key type is **ed25519**. The private key never leaves the VM and is not committed to the repo (see `.gitignore`).

Real output:

```
$ sudo dokku ssh-keys:list
SHA256:GuqAcogMIGBcn/aumsXwmqGl6xCnI63oClUC4ypmK+E NAME="gh-runner" SSHCOMMAND_ALLOWED_KEYS="no-agent-forwarding,no-user-rc,no-X11-forwarding,no-port-forwarding"

$ sudo -u gh-runner -H ssh -i ~/.ssh/id_rsa dokku@localhost apps:list
=====> My Apps
demo
```

### 3.2 Self-hosted runner (inside the VM)

I followed the steps from GitHub → repo → **Settings → Actions → Runners → New self-hosted runner** → *Linux / ARM64* inside the VM, as the `gh-runner` user:

```bash
sudo -u gh-runner -H bash
mkdir ~/actions-runner && cd ~/actions-runner
curl -fsSLO https://github.com/actions/runner/releases/download/v2.339.1/actions-runner-linux-arm64-2.339.1.tar.gz
tar xzf actions-runner-linux-arm64-2.339.1.tar.gz
./config.sh --unattended --url https://github.com/gorkemxkurt/dokku-cicd-homework \
            --token <REGISTRATION_TOKEN> --name lima-dokku --labels dokku,arm64
exit
# install and start it as a systemd service (running as gh-runner):
cd /home/gh-runner/actions-runner
sudo ./svc.sh install gh-runner
sudo ./svc.sh start
```

Instead of copying the registration token from the web page, I got it with `gh api -X POST repos/<owner>/<repo>/actions/runners/registration-token` and passed it straight to `config.sh` through stdin. **The token was never written to any file.**

Real output:

```
$ journalctl -u actions.runner.gorkemxkurt-dokku-cicd-homework.lima-dokku
runsvc.sh: √ Connected to GitHub
runsvc.sh: Current runner version: '2.339.1'
runsvc.sh: Listening for Jobs

$ gh api repos/gorkemxkurt/dokku-cicd-homework/actions/runners --jq '.runners[]|{name,status,os,labels:[.labels[].name]}'
{"labels":["self-hosted","Linux","ARM64","dokku"],"name":"lima-dokku","os":"Linux","status":"online"}
```

### 3.3 Workflow ([.github/workflows/deploy.yml](.github/workflows/deploy.yml))

- `on: push: branches: [main]` (plus `workflow_dispatch` to run it by hand)
- `runs-on: self-hosted`
- `actions/checkout@v4` with `fetch-depth: 0` (Dokku rejects shallow pushes)
- `git push --force dokku@localhost:demo HEAD:refs/heads/main` (the runner is on the same VM as Dokku)
- **Smoke test:** calls `curl http://demo.localhost/version` until `git_rev` in the response equals the short SHA of the pushed commit. If it never matches, the job fails.

The app shows the `GIT_REV` environment variable, which Dokku sets during a deploy, in its `/version` response. This proves the new version is really live.

---

## 4) End-to-end check

**Run #1** (first push, `e41d34d`, v1.0.0): the runner picked up the job, Dokku built and deployed the app, and the smoke test passed.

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

**Run #2**: I changed `VERSION` from 1.0.0 to 1.1.0 and pushed to `main` (`92aedea`):

```
$ curl -s http://demo.localhost:8088/version      # before the push
{"app": "dokku-demo", "version": "1.0.0", "git_rev": "e41d34d", "hostname": "ac385f8be070", ...}

$ git commit -am "Bump demo app to 1.1.0" && git push

$ gh run list
completed  success  Bump demo app to 1.1.0                                         Deploy to Dokku  main  push  43s
completed  success  Demo app, Dockerfile, Lima VM config and Dokku deploy workflow Deploy to Dokku  main  push  53s

$ curl -s http://demo.localhost:8088/version      # after the push (from the Mac)
{"app": "dokku-demo", "version": "1.1.0", "git_rev": "92aedea", "hostname": "6529f409666f", "started_at": "2026-12-18T11:33:54+00:00"}
```

A new container (`6529f409666f`) replaced the old one (`ac385f8be070`). The version and commit match the pushed change.

### Screenshots

GitHub Actions: two pushes, two successful deploys

![Actions runs](docs/screenshots/02-actions-runs.png)

Steps of the deploy job (on the self-hosted runner)

![Deploy job](docs/screenshots/03-deploy-job.png)

The app in a browser on the Mac: `http://demo.localhost:8088` → v1.1.0

![App](docs/screenshots/01-app-v1.1.0.png)

---

## Security notes

- **Public repo + self-hosted runner:** pull requests from forks could run code on the runner. This workflow only runs on `push` to `main` and on `workflow_dispatch`; it has no `pull_request` trigger. Also keep *Settings → Actions → General → "Require approval for all outside collaborators"* turned on.
- The runner runs as a separate, unprivileged `gh-runner` user. This user can reach Dokku only with its SSH key (port and agent forwarding are disabled).
- The private key, the runner registration token, and the `.runner` / `.credentials` files stay in the VM and are not in the repo.

## Cleanup

```bash
# remove the runner from the repo
limactl shell dokku -- sudo bash -c 'cd /home/gh-runner/actions-runner && ./svc.sh stop && ./svc.sh uninstall'
gh api -X POST repos/gorkemxkurt/dokku-cicd-homework/actions/runners/remove-token --jq .token \
  | limactl shell dokku -- sudo -u gh-runner -H bash -c 'read -r T; cd ~/actions-runner && ./config.sh remove --token "$T"'
# stop / delete the VM
limactl stop dokku
limactl delete dokku
```
