@'
#!/bin/bash
set -euo pipefail
echo "Remote setup started..."

# update + prerequisites
sudo apt-get update -y
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg lsb-release unzip

# docker repo + install
sudo mkdir -p /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update -y
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# enable docker
sudo systemctl enable docker.service
sudo systemctl enable containerd.service
sudo systemctl start docker

# add user to docker group
sudo groupadd -f docker || true
sudo usermod -aG docker $USER || true

# ensure project folder exists
if [ ! -d ~/project ]; then
  mkdir -p ~/project
fi

# ensure SSL ownership if present
if [ -f ~/project/ssl/cert.pem ] || [ -f ~/project/ssl/key.pem ]; then
  sudo chown $USER:$USER ~/project/ssl/cert.pem ~/project/ssl/key.pem || true
fi

# start app with docker compose
cd ~/project || { echo "project folder missing"; exit 1; }
if docker compose version >/dev/null 2>&1; then
  docker compose up --build -d
else
  sudo docker compose up --build -d
fi

echo "Remote setup finished."
'@ | Set-Content -Path .\remote_setup.sh -Encoding UTF8
