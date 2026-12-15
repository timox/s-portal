#!/bin/bash
# Script d'optimisation performances ENTREPRISE
# Tuning spécifique pour Guacamole/RDP et Docker

set -e

echo " Optimisation performances VM Debian 12.12 ENTREPRISE"

# Vérification privilèges root
if [[ $EUID -ne 0 ]]; then
   echo " Ce script doit être exécuté en tant que root"
   exit 1
fi

echo " Application optimisations avancées..."

# Optimisations kernel pour RDP/VNC
cat >> /etc/sysctl.conf << 'EOF'

# === Optimisations ENTREPRISE Guacamole/RDP ===

# Optimisations TCP pour sessions RDP
net.core.netdev_max_backlog = 5000
net.core.netdev_budget = 600
net.ipv4.tcp_window_scaling = 1
net.ipv4.tcp_timestamps = 1
net.ipv4.tcp_sack = 1
net.ipv4.tcp_no_metrics_save = 1
net.ipv4.tcp_moderate_rcvbuf = 1

# Optimisations mémoire pour conteneurs
vm.dirty_ratio = 15
vm.dirty_background_ratio = 5
vm.dirty_expire_centisecs = 1500
vm.dirty_writeback_centisecs = 500
vm.min_free_kbytes = 131072

# Optimisations réseau Docker
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.conf.all.forwarding = 1
net.ipv6.conf.all.forwarding = 1

# Optimisations pour sessions multiples
fs.file-max = 2097152
kernel.pid_max = 32768

# Optimisations I/O
vm.vfs_cache_pressure = 50
vm.zone_reclaim_mode = 0
EOF

# Chargement immédiat
sysctl -p

echo " Configuration limites système..."

# Limites pour utilisateurs
cat > /etc/security/limits.d/99-portail-performance.conf << 'EOF'
# Limites ENTREPRISE pour performances Guacamole
* soft nofile 65536
* hard nofile 65536
* soft nproc 32768
* hard nproc 32768

# Limites spécifiques Docker
docker soft nofile 1048576
docker hard nofile 1048576
docker soft nproc 1048576
docker hard nproc 1048576

# Utilisateur guacamole
guacd soft nofile 65536
guacd hard nofile 65536
EOF

echo " Optimisation configuration Docker..."

# Backup configuration Docker existante
if [ -f "/etc/docker/daemon.json" ]; then
    cp /etc/docker/daemon.json /etc/docker/daemon.json.backup
fi

# Configuration Docker optimisée pour ENTREPRISE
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
    "max-file": "5"
  },
  "default-ulimits": {
    "nofile": {
      "name": "nofile",
      "hard": 65536,
      "soft": 65536
    },
    "nproc": {
      "name": "nproc", 
      "hard": 32768,
      "soft": 32768
    }
  },
  "max-concurrent-downloads": 6,
  "max-concurrent-uploads": 6,
  "experimental": false,
  "live-restore": true,
  "userland-proxy": false,
  "iptables": true,
  "ip-forward": true,
  "ip-masq": true,
  "default-address-pools": [
    {
      "base": "172.20.0.0/16",
      "size": 24
    }
  ],
  "dns": ["8.8.8.8", "8.8.4.4"],
  "registry-mirrors": [],
  "insecure-registries": [],
  "features": {
    "buildkit": true
  }
}
EOF

echo " Optimisations spécifiques Guacamole..."

# Configuration PostgreSQL optimisée
mkdir -p /data/guacamole/postgres-config
cat > /data/guacamole/postgres-config/postgresql.conf << 'EOF'
# Configuration PostgreSQL optimisée pour Guacamole ENTREPRISE

# Connexions
max_connections = 50
superuser_reserved_connections = 3

# Mémoire
shared_buffers = 256MB
effective_cache_size = 1GB
work_mem = 8MB
maintenance_work_mem = 64MB

# Checkpoints
checkpoint_completion_target = 0.9
wal_buffers = 16MB
min_wal_size = 1GB
max_wal_size = 4GB

# Performances
random_page_cost = 1.1
effective_io_concurrency = 200
default_statistics_target = 100

# Logging
log_destination = 'stderr'
logging_collector = on
log_min_duration_statement = 1000
log_checkpoints = on
log_connections = on
log_disconnections = on
log_lock_waits = on

# Autovacuum
autovacuum = on
autovacuum_max_workers = 3
autovacuum_naptime = 60s
EOF

echo " Configuration services systemd..."

# Service de monitoring personnalisé
cat > /etc/systemd/system/portail-monitor.service << 'EOF'
[Unit]
Description=ENTREPRISE Performance Monitor
After=docker.service

[Service]
Type=simple
ExecStart=/usr/local/bin/portail-monitor.sh
Restart=always
User=nobody

[Install]
WantedBy=multi-user.target
EOF

# Script de monitoring
cat > /usr/local/bin/portail-monitor.sh << 'EOF'
#!/bin/bash
# Monitoring performances ENTREPRISE

while true; do
    # Vérification espace disque /data
    DISK_USAGE=$(df /data | awk 'NR==2 {print $5}' | sed 's/%//')
    if [ "$DISK_USAGE" -gt 85 ]; then
        logger "ENTREPRISE WARNING: /data disk usage ${DISK_USAGE}%"
    fi
    
    # Vérification mémoire
    MEM_USAGE=$(free | awk 'NR==2{printf "%.0f", $3*100/$2}')
    if [ "$MEM_USAGE" -gt 90 ]; then
        logger "ENTREPRISE WARNING: Memory usage ${MEM_USAGE}%"
    fi
    
    # Vérification conteneurs Docker
    FAILED_CONTAINERS=$(docker ps --filter "status=exited" --filter "status=dead" --format "{{.Names}}" | wc -l)
    if [ "$FAILED_CONTAINERS" -gt 0 ]; then
        logger "ENTREPRISE WARNING: $FAILED_CONTAINERS failed containers"
    fi
    
    sleep 300  # Vérification toutes les 5 minutes
done
EOF

chmod +x /usr/local/bin/portail-monitor.sh

echo "🧹 Configuration nettoyage automatique..."

# Script de nettoyage avancé
cat > /etc/cron.daily/portail-cleanup << 'EOF'
#!/bin/bash
# Nettoyage automatique ENTREPRISE

# Nettoyage Docker
docker system prune -f --volumes --filter "until=24h"
docker image prune -f -a --filter "until=48h"

# Nettoyage logs anciens
find /data/logs -name "*.log" -mtime +7 -delete
find /var/log -name "*.log" -mtime +14 -delete

# Nettoyage enregistrements Guacamole anciens (>30 jours)
find /data/guacamole/record -name "*.webm" -mtime +30 -delete

# Nettoyage cache système
echo 3 > /proc/sys/vm/drop_caches

# Stats post-nettoyage
logger "ENTREPRISE Cleanup: Disk usage /data: $(df -h /data | awk 'NR==2 {print $5}')"
EOF

chmod +x /etc/cron.daily/portail-cleanup

# Script de nettoyage hebdomadaire plus agressif
cat > /etc/cron.weekly/portail-deep-cleanup << 'EOF'
#!/bin/bash
# Nettoyage profond ENTREPRISE

# Arrêt temporaire services non critiques
systemctl stop docker 2>/dev/null || true

# Nettoyage complet Docker
docker system prune -af --volumes

# Defragmentation si ext4
if [ "$(df -T /data | awk 'NR==2 {print $2}')" = "ext4" ]; then
    e4defrag /data
fi

# Redémarrage services
systemctl start docker
sleep 10

# Redémarrage conteneurs via compose
cd /data/pomeguac/environments/prod 2>/dev/null && docker compose restart || true

logger "ENTREPRISE Deep cleanup completed"
EOF

chmod +x /etc/cron.weekly/portail-deep-cleanup

echo "🌡  Configuration surveillance température..."

# Installation lm-sensors si disponible
apt install -y lm-sensors 2>/dev/null || true

# Configuration alertes température
cat > /etc/cron.hourly/temperature-check << 'EOF'
#!/bin/bash
# Vérification température CPU

if command -v sensors &> /dev/null; then
    TEMP=$(sensors | grep -oP 'Core 0.*?\+\K[0-9]+' | head -1)
    if [ "$TEMP" -gt 80 ]; then
        logger "ENTREPRISE WARNING: CPU temperature ${TEMP}°C"
        # Réduction temporaire des performances
        echo powersave > /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor
    elif [ "$TEMP" -lt 60 ]; then
        # Restauration performances
        echo performance > /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor 2>/dev/null || true
    fi
fi
EOF

chmod +x /etc/cron.hourly/temperature-check

echo " Redémarrage services..."

# Activation services
systemctl daemon-reload
systemctl enable portail-monitor
systemctl restart docker

# Test final
echo " Tests des optimisations..."

# Test limites
echo "   - Limite fichiers: $(ulimit -n)"
echo "   - Limite processus: $(ulimit -u)"

# Test Docker
docker info | grep -E "(Storage Driver|Logging Driver)" || true

# Test réseau
echo "   - BBR: $(cat /proc/sys/net/ipv4/tcp_congestion_control)"
echo "   - Buffer réseau: $(cat /proc/sys/net/core/rmem_max)"

echo " Optimisations appliquées!"
echo ""
echo " Statut système optimisé:"
echo "   - Kernel: $(uname -r)"
echo "   - TCP Congestion: $(cat /proc/sys/net/ipv4/tcp_congestion_control)"
echo "   - Swappiness: $(cat /proc/sys/vm/swappiness)"
echo "   - File max: $(cat /proc/sys/fs/file-max)"
echo "   - Docker data: /data/docker"
echo ""
echo " REDÉMARRAGE RECOMMANDÉ pour appliquer toutes les optimisations"
echo "   sudo reboot"
echo ""
echo " Monitoring actif:"
echo "   - Service: portail-monitor"
echo "   - Logs: journalctl -u portail-monitor -f"
echo "   - Métriques: http://localhost:9100/metrics"