-- Neovim 0.11+. Source this file from init.lua or with :luafile.
vim.api.nvim_create_autocmd({ "BufReadPost", "BufNewFile" }, {
  group = vim.api.nvim_create_augroup("Eidolon", { clear = true }),
  pattern = { "*.conf", "*.lua" },
  callback = function(ev)
    local root = vim.fs.root(ev.buf, { "hyprland.conf", "hyprland.lua" })
    if not root then return end
    if ev.file:match("%.conf$") then vim.bo[ev.buf].filetype = "hyprlang" end
    local id = vim.lsp.start({ name = "eidolon", cmd = { "eidolon", "lsp" }, root_dir = root },
                             { bufnr = ev.buf })
    if not id then return end
    for _, action in ipairs({ "preview", "compare", "coverage" }) do
      vim.api.nvim_buf_create_user_command(ev.buf, "Eidolon" .. action:gsub("^%l", string.upper), function()
        local client = vim.lsp.get_client_by_id(id)
        if client then
          client:request("workspace/executeCommand", {
            command = "eidolon." .. action, arguments = { vim.uri_from_bufnr(ev.buf) },
          }, function(err, value) vim.notify(vim.inspect(err or value)) end, ev.buf)
        end
      end, {})
    end
  end,
})
