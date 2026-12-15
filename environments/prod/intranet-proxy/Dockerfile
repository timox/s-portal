# openresty minimal + modules Lua nécessaires pour rdp-intercept.lua
# - lua-resty-http : client HTTP async utilisé pour POST credentials-api
# - cjson.safe : inclus dans openresty base
#
# Base alpine-fat : contient luarocks pré-installé (vs alpine qui est minimal).
FROM openresty/openresty:alpine-fat

# Installer lua-resty-http + lua-resty-openssl via luarocks.
# lua-resty-openssl : optionnel (mTLS), mais sa presence evite le warning
# "mTLS isn't supported" que lua-resty-http logue au premier require().
RUN apk add --no-cache --virtual .build-deps perl gcc musl-dev \
    && /usr/local/openresty/luajit/bin/luarocks install lua-resty-http \
    && /usr/local/openresty/luajit/bin/luarocks install lua-resty-openssl \
    && apk del .build-deps
