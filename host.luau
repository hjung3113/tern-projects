--!strict
-- Local Projects host. The WSL indexer is installed ahead of time.

pcall(tern.fs.mkdir, tern.plugin.data)
tern.block.define("panel", require("./blocks/panel"))

require("./lib/cli").ensure(function(_path, err)
	if err then tern.log.error(err) end
end)
tern.block.define("board", require("./blocks/board"))
