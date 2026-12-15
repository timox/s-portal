# Service anti-bot du portail (tests psychotechniques : captcha, puzzle, quiz).
# Image construite par la CI (release.yml) et publiee sur ghcr.io — aucun
# build ni `npm install` sur les VMs (POMEGUAC_IMAGE_TAG, cf. dot_env.j2).
#
# bookworm-slim plutot qu'alpine : better-sqlite3 fournit des binaires
# precompiles glibc, ce qui evite d'embarquer python3/make/g++ dans l'image.
FROM node:20-bookworm-slim

ENV NODE_ENV=production \
    ANTIBOT_PORT=5000

WORKDIR /app

COPY package.json ./
RUN npm install --omit=dev --no-audit --no-fund \
    && npm cache clean --force

COPY src ./src
COPY public ./public

# /data : SQLite quand ANTIBOT_STORAGE=sqlite. L'utilisateur `node` (uid 1000)
# doit pouvoir y ecrire ; le repertoire hote est cree par le role Ansible.
RUN mkdir -p /data && chown -R node:node /data /app
USER node

EXPOSE 5000
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD node -e "require('http').get('http://127.0.0.1:'+(process.env.ANTIBOT_PORT||5000)+'/health',r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1))"

CMD ["node", "src/app.js"]
