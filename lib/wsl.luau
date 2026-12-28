--!strict
-- Convert only local drive paths and this distribution's WSL shares.
local config = require("./wsl-settings")
local M = {}
function M.ready(): boolean
	return config.distro:match("^[%w_%.%-]+$") ~= nil and config.home:match("^/[^/]") ~= nil
end
function M.linux(cwd: any): string
	if type(cwd) ~= "string" or cwd:find("[%c]") then return "" end
	local p = cwd:gsub("\\", "/")
	if p:sub(1,8):lower() == "//?/unc/" then p = "//" .. p:sub(9)
	elseif p:match("^//%?/%a:/") then p = p:sub(5) end
	local host, distro, rest = p:match("^//([^/]+)/([^/]+)(.*)$")
	if host then
		if (host:lower() ~= "wsl.localhost" and host:lower() ~= "wsl$") or distro:lower() ~= config.distro:lower() then return "" end
		p = if rest == "" then "/" else rest
	end
	local drive, tail = p:match("^(%a):(/.*)$")
	if drive then p = "/mnt/" .. drive:lower() .. tail end
	if p:sub(1,1) ~= "/" or p:sub(1,2) == "//" then return "" end
	for part in p:gmatch("[^/]+") do
		if part == "." or part == ".." then return "" end
	end
	return p
end
function M.windows(p: string): string
	if not M.ready() or p:sub(1,1) ~= "/" or p:sub(1,2) == "//" or p:find("[\\%c:]") then return "" end
	for part in p:gmatch("[^/]+") do
		if part == "." or part == ".." then return "" end
	end
	local drive, tail = p:match("^/mnt/([a-z])(/.*)$")
	if drive then return drive:upper() .. ":" .. tail:gsub("/", "\\") end
	return "\\\\wsl.localhost\\" .. config.distro .. p:gsub("/", "\\")
end
function M.db(): string
	return config.home .. "/.local/share/tern-projects/index.sqlite"
end
function M.argv(exe: string, conductor: boolean?): {string}
	if conductor then
		return {exe, "--distribution", config.distro, "--cd", config.home, "--exec",
			"/usr/bin/env", "PATH=" .. config.path, "/usr/bin/python3", "-I",
			config.home .. "/.local/lib/tern-projects/conductor_bridge.py"}
	end
	return {exe, "--distribution", config.distro, "--cd", config.home, "--exec",
		"/usr/bin/env", "TERN_PROJECTS_HOME=" .. config.home, "PATH=" .. config.path,
		config.home .. "/.local/lib/tern-projects/tern-projects", "--db", M.db()}
end
return M
