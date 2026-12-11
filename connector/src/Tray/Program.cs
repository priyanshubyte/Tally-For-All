using System.Diagnostics;
using System.Text.Json;

// System tray companion. Reads the service's status file; holds no secrets.
using var mutex = new Mutex(true, "Local\\UniMiskTallyTray", out var first);
if (!first) return;
ApplicationConfiguration.Initialize();
Application.Run(new TrayContext());

class TrayContext : ApplicationContext
{
    private readonly NotifyIcon _icon = new() { Visible = true, Icon = SystemIcons.Application };
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = 5000 };
    private readonly ToolStripMenuItem _status = new("Checking…") { Enabled = false };
    private string? _server;

    private static string StatusPath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
        "UniMisk", "TallyConnector", "status.json");

    private static string ServiceExe => Path.Combine(AppContext.BaseDirectory, "UniMiskTallyService.exe");

    public TrayContext()
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add(_status);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Open website", null, (_, _) => OpenWebsite());
        menu.Items.Add("Connect this computer…", null, (_, _) => Pair());
        menu.Items.Add("Disconnect this computer", null, (_, _) => Unpair());
        menu.Items.Add("Restart connector", null, (_, _) => RestartService());
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Close this icon", null, (_, _) => { _icon.Visible = false; ExitThread(); });
        _icon.ContextMenuStrip = menu;
        _icon.DoubleClick += (_, _) => OpenWebsite();
        _timer.Tick += (_, _) => Refresh();
        _timer.Start();
        Refresh();
    }

    private void Refresh()
    {
        var (text, icon) = ("Connector service is not running", SystemIcons.Warning);
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(StatusPath));
            var root = doc.RootElement;
            var state = root.GetProperty("state").GetString();
            _server = root.TryGetProperty("server", out var s) ? s.GetString() : _server;
            var fresh = DateTimeOffset.UtcNow - root.GetProperty("updated").GetDateTimeOffset() < TimeSpan.FromMinutes(2);
            var tallyUp = root.TryGetProperty("tally_reachable", out var t) && t.GetBoolean();
            (text, icon) = (state, fresh, tallyUp) switch
            {
                (_, false, _) => ("Connector service is not running", SystemIcons.Warning),
                ("not_paired", _, _) => ("Not connected to an account yet", SystemIcons.Information),
                ("disconnected", _, _) => ("Disconnected from the website", SystemIcons.Error),
                ("offline", _, _) => ("No internet: work will resume automatically", SystemIcons.Warning),
                (_, _, false) => ("Connected. Waiting for Tally to start", SystemIcons.Warning),
                _ => ("Connected to Tally and the website", SystemIcons.Application),
            };
        }
        catch (Exception e) when (e is IOException or JsonException or KeyNotFoundException
                                      or UnauthorizedAccessException)
        {
        }
        _status.Text = text;
        _icon.Icon = icon;
        _icon.Text = text.Length > 63 ? text[..63] : text;
    }

    private void OpenWebsite()
    {
        if (_server is not null && Uri.TryCreate(_server, UriKind.Absolute, out var uri)
            && (uri.Scheme == Uri.UriSchemeHttps || (uri.Scheme == Uri.UriSchemeHttp && uri.IsLoopback)))
            Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
    }

    private static bool Elevated(string file, params string[] arguments)
    {
        var info = new ProcessStartInfo(file) { UseShellExecute = true, Verb = "runas", WindowStyle = ProcessWindowStyle.Hidden };
        foreach (var a in arguments) info.ArgumentList.Add(a);
        try
        {
            using var process = Process.Start(info)!;
            process.WaitForExit();
            return process.ExitCode == 0;
        }
        catch (System.ComponentModel.Win32Exception)
        {
            return false; // the user declined the administrator prompt
        }
    }

    private static void RestartService() =>
        Elevated("cmd.exe", "/c", "net stop UniMiskTallyConnector & net start UniMiskTallyConnector");

    private void Pair()
    {
        using var form = new Form
        {
            Text = "Connect this computer", Width = 420, Height = 220, FormBorderStyle = FormBorderStyle.FixedDialog,
            StartPosition = FormStartPosition.CenterScreen, MaximizeBox = false, MinimizeBox = false,
        };
        var server = new TextBox { Left = 20, Top = 35, Width = 360, Text = _server ?? "https://" };
        var code = new TextBox { Left = 20, Top = 90, Width = 360, PlaceholderText = "XXXX-XXXX-XXXX" };
        var ok = new Button { Text = "Connect", Left = 280, Top = 130, Width = 100, DialogResult = DialogResult.OK };
        form.Controls.AddRange([
            new Label { Text = "Website address", Left = 20, Top = 12, Width = 300 }, server,
            new Label { Text = "Connection code from the website", Left = 20, Top = 68, Width = 300 }, code, ok,
        ]);
        form.AcceptButton = ok;
        if (form.ShowDialog() != DialogResult.OK) return;
        var success = Elevated(ServiceExe, "pair", "--server", server.Text.Trim(), "--code", code.Text.Trim());
        if (success) RestartService();
        MessageBox.Show(success ? "This computer is now connected."
            : "Could not connect. Check the address and use a new code (codes last 10 minutes).", "UniMisk Tally Connector");
    }

    private void Unpair()
    {
        if (MessageBox.Show("Stop synchronising this computer?", "UniMisk Tally Connector",
                MessageBoxButtons.YesNo) != DialogResult.Yes) return;
        if (Elevated(ServiceExe, "unpair")) RestartService();
    }
}
