#!/bin/bash
# Creation rapide d'une VM KVM pour runner GitHub self-hosted
set -euo pipefail

VM_NAME="github-runner"
VM_RAM_MB=4096
VM_VCPUS=2
VM_DISK_GB=40
VM_BRIDGE="default"          # reseau libvirt (network)
VM_USER="runner"
SSH_PUBKEY_FILE="${HOME}/.ssh/id_rsa.pub"
UBUNTU_CLOUD_IMAGE_URL="https://cloud-images.ubuntu.com/jammy/current/jammy-server-cloudimg-amd64.img"
LIBVIRT_IMAGES_DIR="/var/lib/libvirt/images"

usage() {
  cat <<USAGE
Usage: $0 [options]

Options:
  --name <vm_name>          Nom de la VM (defaut: ${VM_NAME})
  --ram <mb>                RAM en MB (defaut: ${VM_RAM_MB})
  --vcpus <n>               Nombre de vCPU (defaut: ${VM_VCPUS})
  --disk <gb>               Taille disque qcow2 en GB (defaut: ${VM_DISK_GB})
  --network <libvirt_net>   Reseau libvirt (defaut: ${VM_BRIDGE})
  --user <username>         Utilisateur admin dans la VM (defaut: ${VM_USER})
  --ssh-key <pubkey_file>   Cle publique SSH (defaut: ${SSH_PUBKEY_FILE})
  --image-url <url>         URL image cloud Ubuntu (defaut: jammy)
  --help                    Afficher cette aide

Exemple:
  $0 --name gh-runner-01 --ram 8192 --vcpus 4 --disk 80 --network default
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --name) VM_NAME="$2"; shift 2 ;;
    --ram) VM_RAM_MB="$2"; shift 2 ;;
    --vcpus) VM_VCPUS="$2"; shift 2 ;;
    --disk) VM_DISK_GB="$2"; shift 2 ;;
    --network) VM_BRIDGE="$2"; shift 2 ;;
    --user) VM_USER="$2"; shift 2 ;;
    --ssh-key) SSH_PUBKEY_FILE="$2"; shift 2 ;;
    --image-url) UBUNTU_CLOUD_IMAGE_URL="$2"; shift 2 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Option inconnue: $1"; usage; exit 1 ;;
  esac
done

for cmd in qemu-img virsh virt-install cloud-localds curl; do
  command -v "$cmd" >/dev/null 2>&1 || {
    echo "ERREUR: commande manquante: $cmd"
    echo "Installez: sudo apt install -y qemu-kvm libvirt-daemon-system virtinst cloud-image-utils"
    exit 1
  }
done

if [ ! -f "$SSH_PUBKEY_FILE" ]; then
  echo "ERREUR: cle publique introuvable: $SSH_PUBKEY_FILE"
  exit 1
fi

BASE_IMAGE="${LIBVIRT_IMAGES_DIR}/$(basename "$UBUNTU_CLOUD_IMAGE_URL")"
VM_DISK="${LIBVIRT_IMAGES_DIR}/${VM_NAME}.qcow2"
SEED_ISO="${LIBVIRT_IMAGES_DIR}/${VM_NAME}-seed.iso"
CLOUD_INIT_DIR="$(mktemp -d)"
trap 'rm -rf "$CLOUD_INIT_DIR"' EXIT

if virsh dominfo "$VM_NAME" >/dev/null 2>&1; then
  echo "ERREUR: une VM nommee ${VM_NAME} existe deja"
  exit 1
fi

echo "== Preparation image cloud =="
sudo mkdir -p "$LIBVIRT_IMAGES_DIR"
if [ ! -f "$BASE_IMAGE" ]; then
  echo "Telechargement: $UBUNTU_CLOUD_IMAGE_URL"
  sudo curl -L "$UBUNTU_CLOUD_IMAGE_URL" -o "$BASE_IMAGE"
fi

if [ -f "$VM_DISK" ]; then
  echo "ERREUR: disque deja present: $VM_DISK"
  exit 1
fi

sudo qemu-img create -f qcow2 -F qcow2 -b "$BASE_IMAGE" "$VM_DISK" "${VM_DISK_GB}G"

SSH_KEY_CONTENT="$(cat "$SSH_PUBKEY_FILE")"
cat > "${CLOUD_INIT_DIR}/user-data" <<EOF_USER
#cloud-config
hostname: ${VM_NAME}
manage_etc_hosts: true
users:
  - name: ${VM_USER}
    sudo: ALL=(ALL) NOPASSWD:ALL
    groups: [sudo, docker]
    shell: /bin/bash
    ssh_authorized_keys:
      - ${SSH_KEY_CONTENT}
package_update: true
packages:
  - qemu-guest-agent
  - curl
  - git
  - jq
  - ca-certificates
  - docker.io
runcmd:
  - systemctl enable --now qemu-guest-agent
  - systemctl enable --now docker
  - usermod -aG docker ${VM_USER}
final_message: "VM ${VM_NAME} prete pour installation runner GitHub"
EOF_USER

cat > "${CLOUD_INIT_DIR}/meta-data" <<EOF_META
instance-id: ${VM_NAME}
local-hostname: ${VM_NAME}
EOF_META

cloud-localds "${CLOUD_INIT_DIR}/seed.iso" "${CLOUD_INIT_DIR}/user-data" "${CLOUD_INIT_DIR}/meta-data"
sudo mv "${CLOUD_INIT_DIR}/seed.iso" "$SEED_ISO"

echo "== Creation VM KVM =="
sudo virt-install \
  --name "$VM_NAME" \
  --memory "$VM_RAM_MB" \
  --vcpus "$VM_VCPUS" \
  --import \
  --disk "path=${VM_DISK},format=qcow2,bus=virtio" \
  --disk "path=${SEED_ISO},device=cdrom" \
  --os-variant ubuntu22.04 \
  --network "network=${VM_BRIDGE},model=virtio" \
  --graphics none \
  --noautoconsole

echo ""
echo "VM creee: ${VM_NAME}"
echo "Commande console: sudo virsh console ${VM_NAME}"
echo "IP (quand DHCP up): sudo virsh domifaddr ${VM_NAME}"
echo ""
echo "Etapes suivantes dans la VM:"
echo "  1) Installer runner GitHub dans /home/${VM_USER}/actions-runner"
echo "  2) Enregistrer le runner sur le repo voulu"
echo "  3) Installer le service: ./svc.sh install && ./svc.sh start"
