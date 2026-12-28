--!strict
-- The same Rust CLI is prebuilt and installed in WSL. No runtime toolchain.
local wsl = require("./wsl")
local backend = {db = wsl.db, argv = wsl.argv}
function backend.status(): boolean return false end
function backend.ensure(cb: (string?, string?) -> ())
	if tern.runtime.os ~= "windows" or not wsl.ready() then
		cb(nil, "Run scripts/install-wsl.sh in the default WSL distribution first.")
		return
	end
	cb("C:\\Windows\\System32\\wsl.exe", nil)
end
return backend
