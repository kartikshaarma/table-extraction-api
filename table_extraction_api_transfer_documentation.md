# Documentation: Migrating the Table Extraction API to a New GCP Account

This guide provides a walkthrough for migrating the Dockerized table extraction API to a new Google Cloud Platform (GCP) account. The process involves setting up a new Compute Engine virtual machine (VM), installing Docker, configuring the network, and deploying the application using Docker Compose.

### Project File Structure

Before you begin, ensure your project files are organized as follows. You will need to upload these to the VM later in the process.

```
.
├── Dockerfile
├── docker-compose.yml
├── ssl/
│   ├── cert.pem
│   └── key.pem
└── app/
    ├── main.py
    ├── excel_converter.py
    ├── test.pdf
    ├── marker_converter.py
    ├── requirements.txt
    └── processors/
        ├── __init__.py
        ├── utils.py
        ├── mahindra_processor.py
        ├── tata_processor.py
        ├── hyundai_processor.py
        └── camelot_maruti_processor.py
```

---

## Part 1: GCP Environment Setup

This section covers the initial setup within your new GCP account.

### 1.1. Enable the Compute Engine API

First, ensure the Compute Engine API is enabled in your new GCP project. You can typically do this by navigating to the Compute Engine section in the GCP Console, which will prompt you to enable the API if it's not already active.

### 1.2. Create a Compute Engine VM Instance

Create a new VM with the following specifications:

*   **Machine configuration**:
    *   **Series**: E2
    *   **Machine type**: `e2-custom-4-20480` (4 vCPUs, 20 GB memory)
*   **OS and storage**:
    *   **Operating System**: Ubuntu
    *   **Version**: Ubuntu 22.04 LTS Minimal
    *   **Boot disk size**: 30 GB (Balanced persistent disk)
*   **Data protection**:
    *   **Backups**: No backups
*   **Networking**:
    *   Under **Firewall**, check the box to **Allow HTTPS traffic**. This will create a default firewall rule.

![Create GCP VM](1.png)

### 1.3. Configure Firewall Rules

To allow traffic to your application, you need to create specific firewall rules. Navigate to **VPC network -> Firewall**. You will need rules for your application's API ports. The setup uses ports `8080` and `8443`.

**Rule 1: Allow HTTPS on port 8443**
*   **Name**: `default-allow-https` (or a name of your choice)
*   **Type**: Ingress
*   **Targets**: Apply to all
*   **Source IP ranges**: `0.0.0.0/0`
*   **Protocols and ports**: TCP, port `8443`
*   **Action**: Allow
*   **Priority**: 1000

**Rule 2: Allow HTTP on port 8080**
*   **Name**: `default-allow-http` (or a name of your choice)
*   **Type**: Ingress
*   **Targets**: Apply to all
*   **Source IP ranges**: `0.0.0.0/0`
*   **Protocols and ports**: TCP, port `8080`
*   **Action**: Allow
*   **Priority**: 1000

![Firewall Rules]![image info](./2.png)

---

## Part 2: VM Configuration and Docker Installation

After the VM is created, connect to it via SSH to install and configure Docker.

### 2.1. Install Docker Engine

Follow these steps to install a specific version of Docker Engine.

**1. Remove any old Docker installations:**
```bash
sudo apt-get remove docker docker-engine docker.io containerd runc
```

**2. Set up the Docker repository:**
First, update your package index and install the necessary prerequisites.
```bash
sudo apt-get update
sudo apt-get install -y \
    apt-transport-https \
    ca-certificates \
    curl \
    gnupg \
    lsb-release
```

**3. Add Docker’s official GPG key:**
```bash
sudo mkdir -p /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
```

**4. Set up the repository source:**
```bash
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
```

**5. Install Docker Engine and plugins:**
Update the package index again, and then install the required versions.
```bash
sudo apt-get update
VERSION_STRING=5:26.1.3-1~ubuntu.$(lsb_release -rs)~$(lsb_release -cs)
sudo apt-get install -y docker-ce=$VERSION_STRING docker-ce-cli=$VERSION_STRING containerd.io docker-buildx-plugin docker-compose-plugin
```

### 2.2. Docker Post-Installation Configuration

**1. Manage Docker as a non-root user (Recommended):**
This allows you to run Docker commands without `sudo`.
```bash
sudo groupadd docker
sudo usermod -aG docker $USER
```
To apply the new group membership, either log out and log back in, or run the following command:
```bash
newgrp docker
```

**2. Configure Docker to start on boot:**
```bash
sudo systemctl enable docker.service
sudo systemctl enable containerd.service
```

**3. Verify the installation:**
Check the version to confirm the installation was successful.
```bash
docker --version
```
Test that Docker is working by running the "hello-world" container.
```bash
docker run hello-world
```

> **Important Note on Docker Compose:**
> The `docker-compose-plugin` you installed integrates `compose` directly into the Docker CLI. Use `docker compose` (with a space) instead of the older, standalone `docker-compose` (with a hyphen).

---

## Part 3: Application Deployment

Now you are ready to deploy the API.

### 3.1. Upload Project Files and SSL Certificates

1.  Upload your entire project directory to the VM. You can use the `gcloud compute scp` command or another SFTP tool.
2.  Place your existing `cert.pem` and `key.pem` files inside the `ssl/` directory.
3.  Set the correct ownership for the certificate files.
    ```bash
    sudo chown $USER:$USER ./ssl/cert.pem ./ssl/key.pem
    ```

### 3.2. Point Your Domain to the VM

1.  In your DNS provider's dashboard, create or update an **A record** for your domain (`importapi.moval.techkrate.in`) to point to the **external IP address** of your new GCP VM.
2.  You can verify that the DNS has propagated using the `dig` command. The output should be the external IP of your VM.
    ```bash
    dig importapi.moval.techkrate.in +short
    ```

### 3.3. Launch the Application

Navigate to your project's root directory on the VM and run the application using Docker Compose.

```bash
docker compose up --build -d
```
Your Dockerized API should now be running and accessible at the domain you configured.

---

## Appendix: Generating New SSL Certificates with Certbot

If the SSL certificates expire (they expire every 6 months), you can generate new ones for free using Let's Encrypt and Certbot.

**1. Create a temporary firewall rule for port 80:**
Certbot needs to verify domain ownership over port 80.
*   **Name**: `allow-80-for-certbot`
*   **Type**: Ingress
*   **Targets**: Apply to all
*   **Source IP ranges**: `0.0.0.0/0`
*   **Protocols and ports**: TCP, port `80`
*   **Action**: Allow
*   **Priority**: 1000

**2. Install and run Certbot:**
```bash
sudo snap install --classic certbot
sudo ln -s /snap/bin/certbot /usr/bin/certbot
sudo certbot certonly --standalone --preferred-challenges http -d importapi.techkrate.in --agree-tos --email your-email@example.com
```
*(Replace the email with your own)*

**3. Copy the new certificates to your project folder:**
```bash
sudo cp /etc/letsencrypt/live/importapi.techkrate.in/fullchain.pem ./ssl/cert.pem
sudo cp /etc/letsencrypt/live/importapi.techkrate.in/privkey.pem ./ssl/key.pem
```

**4. Set ownership and restart your application:**
```bash
sudo chown $USER:$USER ./ssl/cert.pem ./ssl/key.pem
docker compose down
docker compose up --build -d
```

**5. IMPORTANT: Delete the temporary firewall rule for port 80** once you have successfully generated your certificates.