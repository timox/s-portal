#!/bin/bash
# Script d'optimisation VM Debian 12/13 - Performance maximale avec Zabbix
# Optimisations spécifiques pour Guacamole/RDP

set -e

echo " Optimisation VM Debian pour Guacamole/RDP haute performance"

# Variables
DATA_DIR="/data"
SWAP_SIZE="4G"
DOCKER_DATA_ROOT="/data/docker"
ZABBIX_SERVER="${ZABBIX_SERVER:-zabbix.example.com}"
ZABBIX_VERSION="6.4"

# Vérification privilèges root
if [[ $EUID -ne 0 ]]; then
   echo " Ce script doit être exécuté en tant que root"
   exit 1
fi

echo " Détection version Debian..."
if [ -f "/etc/debian_version" ]; then
    DEBIAN_VERSION=$(cat /etc/debian_version)
    echo "   Version: $DEBIAN_VERSION"
    if grep -q "^12\." /etc/debian_version; then
        echo "   ✓ Debian 12 détecté"
        OS_VERSION="12"
        OS_CODENAME="bookworm"
    elif grep -q "^13\." /etc/debian_version; then
        echo "   ✓ Debian 13 détecté"
        OS_VERSION="13"
        OS_CODENAME="trixie"
    else
        echo "   ️  Version Debian non testée"
        OS_VERSION="unknown"
        OS_CODENAME="bookworm"
    fi
fi

echo " === OPTIMISATIONS CPU ==="
echo "   Configuration CPU Governor en mode performance..."

# Installer cpufrequtils
apt update
apt install -y cpufrequtils cpupower-utils linux-cpupower tuned

# Configurer tuned pour performance
systemctl enable --now tuned
tuned-adm profile throughput-performance

# Vérifier et configurer CPU governor
if [ -d "/sys/devices/system/cpu/cpu0/cpufreq" ]; then
    # Configurer governor en mode performance
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
        echo "performance" > $cpu 2>/dev/null || true
    done
    
    # Configuration permanente
    cat > /etc/default/cpufrequtils << 'EOF'
GOVERNOR="performance"
MIN_SPEED="0"
MAX_SPEED="0"
EOF

    echo "   ✓ CPU Governor configuré en mode PERFORMANCE"
else
    echo "   ️  CPU frequency scaling non disponible (VM?)"
fi

echo " === OPTIMISATIONS DISQUE ET I/O ==="

# Optimisations mount options pour ext4/xfs
if findmnt -n -o FSTYPE / | grep -q ext4; then
    echo "   Optimisation ext4 détectée"
    mount -o remount,noatime,nodiratime /
    sed -i 's/errors=remount-ro/errors=remount-ro,noatime,nodiratime,commit=60/g' /etc/fstab
elif findmnt -n -o FSTYPE / | grep -q xfs; then
    echo "   Optimisation XFS détectée"
    mount -o remount,noatime,nodiratime,nobarrier /
fi

# Configuration I/O Scheduler optimisé
echo "   Configuration I/O Scheduler..."
for disk in /sys/block/sd*/queue/scheduler /sys/block/vd*/queue/scheduler /sys/block/nvme*/queue/scheduler; do
    if [ -f "$disk" ]; then
        # Utiliser noop/none pour VMs
        if dmesg | grep -q "Hypervisor detected"; then
            echo "none" > $disk 2>/dev/null || echo "noop" > $disk 2>/dev/null || true
            echo "   ✓ I/O Scheduler: none/noop (VM optimisé)"
        else
            echo "mq-deadline" > $disk 2>/dev/null || true
            echo "   ✓ I/O Scheduler: mq-deadline"
        fi
        
        # Augmenter read-ahead pour streaming RDP
        disk_path=$(dirname $disk)
        echo 512 > $disk_path/read_ahead_kb 2>/dev/null || true
        echo 256 > $disk_path/nr_requests 2>/dev/null || true
    fi
done

# Synchronisation des écritures optimisée
cat > /etc/sysctl.d/99-disk-performance.conf << 'EOF'
# Optimisations disque
vm.dirty_ratio = 40
vm.dirty_background_ratio = 10
vm.dirty_expire_centisecs = 6000
vm.dirty_writeback_centisecs = 1000
vm.vfs_cache_pressure = 50
vm.swappiness = 1
vm.zone_reclaim_mode = 0
EOF

echo " === OPTIMISATIONS RÉSEAU POUR RDP/GUACAMOLE ==="

cat > /etc/sysctl.d/99-rdp-network.conf << 'EOF'
# Optimisations réseau spécifiques RDP/Guacamole

# === Buffers augmentés pour streaming RDP ===
# 32MB pour flux vidéo fluides
net.core.rmem_default = 524288
net.core.rmem_max = 33554432
net.core.wmem_default = 524288
net.core.wmem_max = 33554432
net.ipv4.tcp_rmem = 4096 524288 33554432
net.ipv4.tcp_wmem = 4096 524288 33554432

# === TCP optimizations pour latence RDP ===
# BBR pour meilleure gestion congestion
net.ipv4.tcp_congestion_control = bbr
net.core.default_qdisc = fq

# Désactiver timestamps pour réduire overhead
net.ipv4.tcp_timestamps = 0

# Fast recovery et SACK
net.ipv4.tcp_sack = 1
net.ipv4.tcp_fack = 1
net.ipv4.tcp_recovery = 1

# Window scaling pour grandes fenêtres
net.ipv4.tcp_window_scaling = 1

# Réduire latence
net.ipv4.tcp_low_latency = 1
net.ipv4.tcp_fastopen = 3

# === Connection handling pour sessions multiples ===
net.core.netdev_max_backlog = 5000
net.core.somaxconn = 65535
net.ipv4.tcp_max_syn_backlog = 8192
net.ipv4.ip_local_port_range = 1024 65535
net.ipv4.tcp_tw_reuse = 1
net.ipv4.tcp_fin_timeout = 30

# === Optimisations MTU pour RDP ===
# Éviter fragmentation
net.ipv4.tcp_mtu_probing = 1
net.ipv4.tcp_base_mss = 1024

# === Pour Docker/Guacamole ===
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1

# === Tuning pour nombreuses connexions RDP ===
net.ipv4.tcp_max_orphans = 262144
net.ipv4.tcp_max_tw_buckets = 262144
net.ipv4.tcp_keepalive_time = 300
net.ipv4.tcp_keepalive_probes = 5
net.ipv4.tcp_keepalive_intvl = 30

# === Optimisation interruptions réseau ===
net.core.netdev_budget = 600
net.core.netdev_budget_usecs = 8000
EOF

# Charger module TCP BBR
modprobe tcp_bbr 2>/dev/null || true
echo "tcp_bbr" >> /etc/modules-load.d/bbr.conf

echo "🧠 === OPTIMISATIONS MÉMOIRE ==="

# Configuration SWAP optimisée
if [ ! -f /swapfile ]; then
    fallocate -l ${SWAP_SIZE} /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo "/swapfile none swap sw,pri=1 0 0" >> /etc/fstab
fi

# Transparent Huge Pages - désactiver pour Guacamole/PostgreSQL
echo never > /sys/kernel/mm/transparent_hugepage/enabled
echo never > /sys/kernel/mm/transparent_hugepage/defrag

cat > /etc/systemd/system/disable-thp.service << 'EOF'
[Unit]
Description=Disable Transparent Huge Pages
After=sysinit.target local-fs.target

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'echo never > /sys/kernel/mm/transparent_hugepage/enabled && echo never > /sys/kernel/mm/transparent_hugepage/defrag'

[Install]
WantedBy=multi-user.target
EOF
systemctl enable disable-thp.service

echo " === LIMITES SYSTÈME POUR SESSIONS RDP ==="

cat > /etc/security/limits.d/99-rdp-performance.conf << 'EOF'
# Limites pour support nombreuses sessions RDP
* soft nofile 1048576
* hard nofile 1048576
* soft nproc 131072
* hard nproc 131072
* soft memlock unlimited
* hard memlock unlimited
root soft nofile 1048576
root hard nofile 1048576
EOF

cat > /etc/sysctl.d/99-limits.conf << 'EOF'
fs.file-max = 2097152
fs.nr_open = 1048576
kernel.pid_max = 4194304
kernel.threads-max = 1048576
EOF

echo " === OPTIMISATIONS DOCKER POUR GUACAMOLE ==="

if ! command -v docker &> /dev/null; then
    echo "   Installation Docker..."
    curl -fsSL https://get.docker.com | bash
fi

mkdir -p /etc/docker
cat > /etc/docker/daemon.json << 'EOF'
{
  "data-root": "/data/docker",
  "storage-driver": "overlay2",
  "storage-opts": [
    "overlay2.override_kernel_check=true"
  ],
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3",
    "compress": "true"
  },
  "default-ulimits": {
    "nofile": {
      "name": "nofile",
      "hard": 1048576,
      "soft": 1048576
    }
  },
  "max-concurrent-downloads": 10,
  "max-concurrent-uploads": 5,
  "live-restore": true,
  "userland-proxy": false,
  "default-address-pools": [
    {
      "base": "172.20.0.0/14",
      "size": 24
    }
  ],
  "features": {
    "buildkit": true
  },
  "default-runtime": "runc",
  "runtimes": {
    "runc": {
      "path": "runc"
    }
  }
}
EOF

systemctl restart docker || true

echo "📡 === INSTALLATION AGENT ZABBIX ==="

# Installation agent Zabbix
echo "   Installation Zabbix Agent 2..."
wget -q https://repo.zabbix.com/zabbix/${ZABBIX_VERSION}/debian/pool/main/z/zabbix-release/zabbix-release_${ZABBIX_VERSION}-2+debian${OS_VERSION}_all.deb
dpkg -i zabbix-release_*.deb
apt update
apt install -y zabbix-agent2 zabbix-agent2-plugin-*

# Configuration Zabbix Agent
cat > /etc/zabbix/zabbix_agent2.conf << EOF
# Configuration Zabbix Agent 2
Server=${ZABBIX_SERVER}
ServerActive=${ZABBIX_SERVER}
Hostname=$(hostname -f)
LogFileSize=10
EnablePersistentBuffer=1
PersistentBufferPeriod=1h

# Monitoring Docker
Plugins.Docker.Endpoint=unix:///var/run/docker.sock

# Monitoring système
AllowKey=system.run[*]
UnsafeUserParameters=1

# Custom: Monitoring Guacamole
UserParameter=guacamole.sessions,docker exec guacamole-guacd sh -c 'ps aux | grep -c guacd' 2>/dev/null || echo 0
UserParameter=rdp.connections,ss -tn state established '( dport = :3389 or sport = :3389 )' | wc -l
UserParameter=docker.unhealthy,docker ps --filter health=unhealthy --format "{{.Names}}" | wc -l
EOF

systemctl enable --now zabbix-agent2

echo "🔍 === MONITORING ET MAINTENANCE ==="

# Script monitoring spécifique RDP/Guacamole
cat > /usr/local/bin/rdp-monitor.sh << 'EOF'
#!/bin/bash
# Monitoring RDP/Guacamole performance

# Vérifier latence réseau moyenne
check_latency() {
    local sum=0
    local count=0
    for conn in $(ss -tn state established '( dport = :3389 or sport = :3389 )' | awk 'NR>1 {print $4}' | cut -d: -f1); do
        if ping -c 1 -W 1 $conn &>/dev/null; then
            latency=$(ping -c 1 -W 1 $conn | grep 'time=' | cut -d'=' -f4 | cut -d' ' -f1)
            sum=$(echo "$sum + $latency" | bc)
            count=$((count + 1))
        fi
    done
    if [ $count -gt 0 ]; then
        avg=$(echo "scale=2; $sum / $count" | bc)
        echo "RDP_AVG_LATENCY:$avg"
    fi
}

# Vérifier bande passante RDP
check_bandwidth() {
    local bw=$(ss -i state established '( dport = :3389 or sport = :3389 )' | grep -oP 'bw:\K[0-9]+' | awk '{sum+=$1} END {print sum}')
    echo "RDP_TOTAL_BANDWIDTH:${bw:-0}"
}

# Logger si problèmes
check_latency
check_bandwidth
EOF
chmod +x /usr/local/bin/rdp-monitor.sh

# Ajouter au cron
echo "*/5 * * * * /usr/local/bin/rdp-monitor.sh >> /var/log/rdp-monitor.log 2>&1" | crontab -l | { cat; echo "*/5 * * * * /usr/local/bin/rdp-monitor.sh >> /var/log/rdp-monitor.log 2>&1"; } | crontab -

# Script de maintenance
cat > /etc/cron.daily/vm-maintenance << 'EOF'
#!/bin/bash
# Maintenance quotidienne VM

# Nettoyer cache
apt-get clean
journalctl --vacuum-time=7d

# Docker cleanup
if command -v docker &> /dev/null; then
    docker system prune -af --volumes --filter "until=24h"
fi

# Nettoyer vieux enregistrements Guacamole
find /data/guacamole/record -name "*.webm" -mtime +30 -delete 2>/dev/null || true

# Optimiser PostgreSQL si présent
docker exec guacamole-postgres psql -U guacamole -c "VACUUM ANALYZE;" 2>/dev/null || true

# Défragmenter si charge faible
if [ $(cat /proc/loadavg | cut -d' ' -f1 | cut -d'.' -f1) -lt 2 ]; then
    for fs in $(findmnt -t ext4 -n -o TARGET); do
        e4defrag $fs 2>/dev/null || true
    done
fi
EOF
chmod +x /etc/cron.daily/vm-maintenance

echo " === OPTIMISATIONS SPÉCIFIQUES HYPERVISEUR ==="

if systemd-detect-virt &>/dev/null; then
    VIRT_TYPE=$(systemd-detect-virt)
    echo "   Hyperviseur détecté: $VIRT_TYPE"
    
    case "$VIRT_TYPE" in
        vmware)
            apt-get install -y open-vm-tools
            systemctl enable --now vmtoolsd
            # Optimisations VMware pour RDP
            echo "options vmw_balloon enable=1" > /etc/modprobe.d/vmware.conf
            echo "options vmxnet3 num_rx_queues=4 num_tx_queues=4" >> /etc/modprobe.d/vmware.conf
            ;;
        kvm|qemu)
            apt-get install -y qemu-guest-agent
            systemctl enable --now qemu-guest-agent
            # Optimisations VirtIO
            echo "options virtio_net napi_weight=128" > /etc/modprobe.d/virtio.conf
            echo "options virtio_blk num_request_queues=4" >> /etc/modprobe.d/virtio.conf
            ;;
    esac
fi

echo " Application des optimisations..."

sysctl -p /etc/sysctl.d/99-disk-performance.conf
sysctl -p /etc/sysctl.d/99-rdp-network.conf
sysctl -p /etc/sysctl.d/99-limits.conf
systemctl daemon-reload

echo " === OPTIMISATIONS COMPLÈTES ==="
echo ""
echo " État système:"
echo "   CPU Governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo 'N/A')"
echo "   Tuned Profile: $(tuned-adm active | grep -oP 'Current active profile: \K.*')"
echo "   TCP Congestion: $(cat /proc/sys/net/ipv4/tcp_congestion_control)"
echo "   Network Buffers: $(cat /proc/sys/net/core/rmem_max) bytes"
echo ""
echo " Monitoring:"
echo "   - Zabbix Agent: systemctl status zabbix-agent2"
echo "   - RDP Monitor: /var/log/rdp-monitor.log"
echo "   - Grafana: Connecté via plugin Zabbix"
echo ""
echo " Optimisations RDP/Guacamole appliquées:"
echo "   ✓ TCP BBR activé pour meilleur débit"
echo "   ✓ Buffers réseau augmentés à 32MB"
echo "   ✓ Low latency mode activé"
echo "   ✓ MTU probing pour éviter fragmentation"
echo "   ✓ Zabbix monitoring RDP sessions"
echo ""
echo " Redémarrage recommandé: sudo reboot"