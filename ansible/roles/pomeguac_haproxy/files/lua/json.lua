-- Minimal JSON module for haproxy-lua-http
-- auth-request.lua does not use JSON encoding/decoding,
-- but haproxy-lua-http.lua requires this module at load time.
-- Full implementation (dkjson) can replace this if JSON features are needed.

local M = {}

function M.encode(obj)
    if type(obj) == "string" then
        return '"' .. obj:gsub('"', '\\"') .. '"'
    elseif type(obj) == "number" or type(obj) == "boolean" then
        return tostring(obj)
    elseif type(obj) == "table" then
        local parts = {}
        -- Detect array vs object
        local is_array = (#obj > 0)
        if is_array then
            for _, v in ipairs(obj) do
                parts[#parts + 1] = M.encode(v)
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, v in pairs(obj) do
                parts[#parts + 1] = '"' .. tostring(k) .. '":' .. M.encode(v)
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return "null"
end

function M.decode(str)
    -- Stub: not used by auth-request
    return nil, "json.decode not implemented in stub"
end

return M
