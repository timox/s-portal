# Image Guacamole officielle avec extension Secure File Transfer
FROM guacamole/guacamole:1.6.0

USER root

# L'entrypoint utilise GUACAMOLE_HOME (/etc/guacamole) comme template :
# il symlinke les JARs de /etc/guacamole/extensions/ dans le GUACAMOLE_HOME
# temporaire au demarrage.
RUN mkdir -p /etc/guacamole/extensions
COPY --chown=guacamole:guacamole \
     target/guacamole-filetransfer.jar \
     /etc/guacamole/extensions/guacamole-filetransfer.jar

USER guacamole
