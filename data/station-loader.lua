-- The service owns these rules only while its second screen is reserved.
local runtime = os.getenv("XDG_RUNTIME_DIR")
local reserve = runtime and loadfile(runtime .. "/duoomarchy/station-monitor.lua")
if reserve then reserve() end
