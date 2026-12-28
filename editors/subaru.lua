-- Neovim 0.11+. Source this file from init.lua or with :luafile.
vim.api.nvim_create_autocmd({ "BufReadPost", "BufNewFile" }, {
  group = vim.api.nvim_create_augroup("Subaru", { clear = true }),
  pattern = { "*.conf", "*.lua" },
  callback = function(ev)
    local root = vim.fs.root(ev.buf, { "hyprland.conf", "hyprland.lua" })
    if not root then return end
    if ev.file:match("%.conf$") then vim.bo[ev.buf].filetype = "hyprlang" end
    local id = vim.lsp.start({ name = "subaru", cmd = { "subaru", "lsp" }, root_dir = root },
                             { bufnr = ev.buf })
    if not id then return end
    for _, action in ipairs({ "preview", "compare", "coverage" }) do
      vim.api.nvim_buf_create_user_command(ev.buf, "Subaru" .. action:gsub("^%l", string.upper), function()
        local client = vim.lsp.get_client_by_id(id)
        if client then
          client:request("workspace/executeCommand", {
            command = "subaru." .. action, arguments = { vim.uri_from_bufnr(ev.buf) },
          }, function(err, value)
            if err then vim.notify(err.message, vim.log.levels.ERROR)
            elseif action == "coverage" and value then
              vim.notify(("%d records · %d fully checked · %d partial · %d unknown"):format(
                value.total, value.validated, value.partial, value.unknown))
            elseif value then vim.notify(value) end end, ev.buf)
        end
      end, {})
    end
  end,
})
