// Runs from a private folder beside HaidoOpen.exe. Keep the old client alive
// through verification and extraction, and wait for its explicit approval.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

static class HaidoUpdate
{
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\HaidoAssistantOpen";
    const string Client = "HaidoOpen.exe";
    static readonly string Work = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
    static readonly string Root = Path.GetDirectoryName(Work);
    static readonly string Payload = Path.Combine(Work, "payload");
    static readonly string Backup = Path.Combine(Work, "previous");
    static readonly string[] Parts = { Client, "Uninstall.exe", "_internal" };

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int MessageBox(IntPtr owner, string text, string caption, uint type);

    static void Require(bool ok)
    {
        if (!ok) throw new InvalidOperationException();
    }

    static void Real(string path)
    {
        Require((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0);
    }

    static bool Same(string a, string b)
    {
        return String.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'),
                             StringComparison.OrdinalIgnoreCase);
    }

    static void CheckInstall(RegistryKey key, string oldVersion)
    {
        Require(Same((string)key.GetValue("InstallLocation"), Root));
        Require((string)key.GetValue("DisplayVersion") == oldVersion);
        Real(Root);
        foreach (string part in Parts) Real(Path.Combine(Root, part));
        Require(FileVersionInfo.GetVersionInfo(Path.Combine(Root, Client)).ProductVersion == oldVersion);
    }

    static Process Start(string dir, string name, string args)
    {
        return Process.Start(new ProcessStartInfo(Path.Combine(dir, name), args) {
            WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true
        });
    }

    static void Extract(string version, string digest)
    {
        string name = "Haido-Setup-" + version + ".exe";
        string setup = Path.Combine(Work, name);
        Real(setup);
        Require(!Directory.Exists(Payload) && !Directory.Exists(Backup));
        // Deny writes and deletion between the last integrity check and NSIS startup.
        using (var file = File.Open(setup, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (var sha = SHA256.Create())
        {
            string actual = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "");
            Require(String.Equals(actual, digest, StringComparison.OrdinalIgnoreCase));
            Require(FileVersionInfo.GetVersionInfo(setup).ProductVersion == version);
            using (var installer = Start(Work, name, "/S /STAGE"))
                Require(installer.WaitForExit(120000) && installer.ExitCode == 0);
        }
        Real(Payload);
        foreach (string part in Parts) Real(Path.Combine(Payload, part));
        Real(Path.Combine(Payload, "_internal", "HaidoUpdate.exe"));
        Require(FileVersionInfo.GetVersionInfo(Path.Combine(Payload, Client)).ProductVersion == version);
    }

    static void Move(string from, string to, string name)
    {
        string src = Path.Combine(from, name), dst = Path.Combine(to, name);
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                if (name == "_internal") Directory.Move(src, dst);
                else File.Move(src, dst);
                return;
            }
            catch (IOException) { if (attempt == 20) throw; }
            catch (UnauthorizedAccessException) { if (attempt == 20) throw; }
            Thread.Sleep(150);
        }
    }

    static int Replace(RegistryKey key, string oldVersion, string version)
    {
        var undo = new Stack<Action>();
        try
        {
            CheckInstall(key, oldVersion);
            Require(Process.GetProcessesByName("League of Legends").Length == 0);
            Directory.CreateDirectory(Backup);
            Real(Backup);
            foreach (string part in Parts)
            {
                string name = part;
                Move(Root, Backup, name);
                undo.Push(delegate { Move(Backup, Root, name); });
            }
            // The executable is the last file made available at the original path.
            for (int i = Parts.Length - 1; i >= 0; --i)
            {
                string name = Parts[i];
                Move(Payload, Root, name);
                undo.Push(delegate { Move(Root, Payload, name); });
            }
            key.SetValue("DisplayVersion", version);
            undo.Push(delegate { key.SetValue("DisplayVersion", oldVersion); });
            using (var child = Start(Root, Client, "--updated " + Path.GetFileName(Work)))
            {
                for (int i = 0; i < 150; ++i)
                {
                    Require(!child.WaitForExit(200));
                    if (File.Exists(Path.Combine(Work, "started"))) return 0;
                }
                // A slow startup is never a reason to replace files under a live process.
                return 5;
            }
        }
        catch
        {
            try
            {
                while (undo.Count != 0) undo.Pop()();
                using (Start(Root, Client, "--autostart")) { }
                MessageBox(IntPtr.Zero, "更新未完成，已重新启动原版本。请稍后再试。", "海斗助手", 48);
            }
            catch
            {
                MessageBox(IntPtr.Zero, "更新未完成。请保留备份并重新安装。备份位置为 " + Backup, "海斗助手", 16);
            }
            return 4;
        }
    }

    static int Main(string[] args)
    {
        try
        {
            Require(args.Length == 3 && Regex.IsMatch(Path.GetFileName(Work), @"\A\.haido-update-[0-9a-f]{32}\z"));
            Real(Work);
            string version = args[1];
            Require(Regex.IsMatch(version, @"\A[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}\z"));
            using (var user = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
            using (var key = user.OpenSubKey(Key, true))
            using (var parent = Process.GetProcessById(Int32.Parse(args[0])))
            {
                string oldVersion = (string)key.GetValue("DisplayVersion");
                Require(new Version(version) > new Version(oldVersion));
                CheckInstall(key, oldVersion);
                Require(parent.Handle != IntPtr.Zero && Same(parent.MainModule.FileName, Path.Combine(Root, Client)));
                Extract(version, args[2]);
                File.WriteAllText(Path.Combine(Work, "ready"), version);
                for (int i = 0; i < 300; ++i)
                {
                    if (File.Exists(Path.Combine(Work, "cancel"))) return 2;
                    if (File.Exists(Path.Combine(Work, "go")))
                    {
                        Require(parent.WaitForExit(60000));
                        int result = Replace(key, oldVersion, version);
                        if (result == 0) File.WriteAllText(Path.Combine(Work, "complete"), version);
                        return result;
                    }
                    Thread.Sleep(100);
                }
                return 2;
            }
        }
        catch { return 3; }
    }
}
