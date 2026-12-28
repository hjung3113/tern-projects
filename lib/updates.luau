--!strict
-- Only local Tern CLI discovery remains. No update or installation API.
local function tern_executable(): string
	local windows = tern.runtime.os == "windows"
	local name = if windows then "tern.com" else "tern"
	local candidates = {}
	for directory in (tern.getenv("PATH") or ""):gmatch(if windows then "[^;]+" else "[^:]+") do
		if windows then directory = directory:gsub('^"(.*)"$', "%1") end
		-- Resolve only absolute entries; do not search the plugin's working directory.
		if directory:sub(1, 1) == "/" or (windows and directory:match("^%a:[/\\]")) then
			table.insert(candidates, directory .. "/" .. name)
		end
	end
	local home = tern.getenv("HOME") or tern.getenv("USERPROFILE")
	if home and not windows then table.insert(candidates, home .. "/.local/bin/tern") end
	if tern.runtime.os == "macos" then
		if home then table.insert(candidates, home .. "/Applications/Tern.app/Contents/MacOS/tern") end
		table.insert(candidates, "/Applications/Tern.app/Contents/MacOS/tern")
	end
	for _, path in candidates do
		if tern.fs.exists(path) then return path end
	end
	-- Preserve the platform's own executable lookup for other installation layouts.
	return name
end

return {tern_executable = tern_executable}
