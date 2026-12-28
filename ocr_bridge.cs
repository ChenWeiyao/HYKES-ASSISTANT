// 使用本机 Windows.Media.Ocr。每次只截前台游戏客户区内指定的带状区域。
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Windows.Foundation;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

static class OcrBridge
{
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct ProcessEntry
    {
        public uint Size, Usage, Pid;
        public UIntPtr Heap;
        public uint Module, Threads, Parent, Priority, Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Exe;
    }
    [DllImport("user32")] static extern bool SetProcessDpiAwarenessContext(IntPtr mode);
    [DllImport("user32")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32")] static extern IntPtr WindowFromPoint(System.Drawing.Point position);
    [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32")] static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32")] static extern bool ClientToScreen(IntPtr window, ref System.Drawing.Point point);
    [DllImport("user32")] static extern bool IsIconic(IntPtr window);
    [DllImport("kernel32")] static extern IntPtr CreateToolhelp32Snapshot(uint type, uint pid);
    [DllImport("kernel32", CharSet = CharSet.Unicode)] static extern bool Process32First(IntPtr snap, ref ProcessEntry item);
    [DllImport("kernel32", CharSet = CharSet.Unicode)] static extern bool Process32Next(IntPtr snap, ref ProcessEntry item);
    [DllImport("kernel32")] static extern bool CloseHandle(IntPtr handle);

    // 只枚举进程名，不打开游戏进程或读取其内存。
    static bool IsGame(IntPtr window)
    {
        uint pid;
        if (window == IntPtr.Zero || IsIconic(window) ||
            GetWindowThreadProcessId(window, out pid) == 0) return false;
        IntPtr snapshot = CreateToolhelp32Snapshot(2, 0);
        if (snapshot == new IntPtr(-1)) return false;
        try
        {
            var item = new ProcessEntry { Size = (uint)Marshal.SizeOf(typeof(ProcessEntry)) };
            if (!Process32First(snapshot, ref item)) return false;
            do
            {
                if (item.Pid == pid)
                    return String.Equals(item.Exe, "League of Legends.exe", StringComparison.OrdinalIgnoreCase);
            } while (Process32Next(snapshot, ref item));
            return false;
        }
        finally { CloseHandle(snapshot); }
    }

    static string Scan(string area)
    {
        IntPtr window = GetForegroundWindow();
        Rect r;
        var origin = new System.Drawing.Point();
        if (!IsGame(window) || !GetClientRect(window, out r) ||
            !ClientToScreen(window, ref origin) || r.Right < 320 || r.Bottom < 180) return "-";
        // 前台判定失败时返回 "-"，与画面可读但未匹配到商店的情况分开。
        // 商店和卡片各自居中取样，保持原有卡片识别的横向比例。
        bool cards = area == "scan" || area == "scan-review", fast = area == "shop-fast";
        Rectangle band = Band(r.Right, r.Bottom, area);
        int w = band.Width, h = band.Height;
        int x = origin.X + band.X, y = origin.Y + band.Y;
        // 前台游戏被其他置顶窗口挡住时放弃本次检测，避免跨窗口误读。
        if (WindowFromPoint(new System.Drawing.Point(x + w/2, y + h/2)) != window ||
            WindowFromPoint(new System.Drawing.Point(x, y)) != window ||
            WindowFromPoint(new System.Drawing.Point(x+w-1, y)) != window ||
            WindowFromPoint(new System.Drawing.Point(x, y+h-1)) != window ||
            WindowFromPoint(new System.Drawing.Point(x+w-1, y+h-1)) != window) return "-";
        if (fast)
            for (int col = 1; col < 4; col++)
            for (int row = 1; row < 4; row++)
                if (WindowFromPoint(new System.Drawing.Point(x+w*col/4, y+h*row/4)) != window) return "-";
        // 复读时一次取到卡名和下方刷新键。新增区域被挡时仍按原来的卡名带识别。
        int basis = LayoutHeight(r.Right, r.Bottom);
        int top = (r.Bottom - basis) / 2 - band.Y;
        int square = Math.Min(r.Right, r.Bottom);
        if (area == "scan-review" && basis >= 540)
        {
            int extended = top + (basis-square)/2 + square * 74 / 100;
            bool clear = ButtonsVisible(window, x+w/2, y+top, basis) &&
                         (basis == square || ButtonsVisible(window, x+w/2, y+top+(basis-square)/2, square));
            if (clear && WindowFromPoint(new System.Drawing.Point(x, y+extended-1)) == window &&
                WindowFromPoint(new System.Drawing.Point(x+w-1, y+extended-1)) == window) h = extended;
        }
        using (var region = new Bitmap(w, h, PixelFormat.Format32bppRgb))
        {
            using (var graphics = Graphics.FromImage(region))
            {
                if (window != GetForegroundWindow()) return "-";
                graphics.CopyFromScreen(x, y, 0, 0, region.Size, CopyPixelOperation.SourceCopy);
            }
            if (window != GetForegroundWindow()) return "-";
            if (h > band.Height)
            {
                string reviewed = ReviewScreen(region, new Rectangle(0, 0, w, band.Height), basis, top, square, window);
                return window == GetForegroundWindow() ? reviewed : "-";
            }
            string result = fast ? FastShop(region, new Rectangle(0,0,w,h), LayoutHeight(r.Right, r.Bottom))
                                 : Recognize(region, cards);
            if (area == "scan-review" && window == GetForegroundWindow())
                result = ReviewCard(region, result);
            return window == GetForegroundWindow() ? result : "-";
        }
    }

    static bool ButtonsVisible(IntPtr window, int center, int top, int basis, bool four = false)
    {
        for (double slot = four ? -1.5 : -1; slot <= 1.5; slot++)
        for (int edge = -1; edge <= 1; edge++)
            if (WindowFromPoint(new System.Drawing.Point(center + (int)(basis*(369*slot+6+24*edge)/1080),
                    top + basis*766/1080)) != window) return false;
        return true;
    }

    // 以 1080p 坐标稀疏读底色，再校验居中的圆形箭头。只传对应卡位的可用状态，
    // 不把按钮传给文字 OCR。无法确认的图案和底色返回未知，不能推断升阶或双刷。
    static char RerollButton(Bitmap image, int basis, int top, double slot)
    {
        if (basis < 540) return '?';
        double scale = basis / 1080d;
        int center = image.Width/2;
        double dx = 6 + 369*slot;
        if (center < (Math.Abs(dx)+26)*scale || top + 754*scale < 0 ||
            top + 778*scale >= image.Height) return '?';
        int brown = 0, gray = 0;
        for (int y = -10; y <= 10; y += 5)
        for (int x = -25; x <= 25; x += 5)
        {
            if (Math.Abs(x) < 15) continue;
            Color p = image.GetPixel(center + (int)Math.Floor((dx+x)*scale+.5), top + (int)Math.Floor((766+y)*scale+.5));
            if (p.R >= 43 && p.R <= 95 && p.R-p.G >= 7 && p.G-p.B >= 7 && p.R-p.B >= 22) brown++;
            if (p.R >= 19 && p.R <= 42 && p.G >= 26 && p.G <= 46 && p.B >= 27 && p.B <= 49 && p.B+1 >= p.R) gray++;
        }
        if (Math.Max(brown, gray) < 26) return '?';
        bool ready = brown > gray;
        int left=14, right=-14, upper=12, lower=-12, count=0;
        var shape = new bool[27,23];
        for (int y=-11; y<=11; y++)
        for (int x=-13; x<=13; x++)
        {
            Color p = image.GetPixel(center + (int)Math.Floor((dx+x)*scale+.5), top + (int)Math.Floor((766+y)*scale+.5));
            if (p.R < (ready ? 120 : 59) || p.G < (ready ? 95 : 55)) continue;
            shape[x+13,y+11] = true;
            left = Math.Min(left,x); right = Math.Max(right,x);
            upper = Math.Min(upper,y); lower = Math.Max(lower,y);
            count++;
        }
        int cx = (int)Math.Round((left+right)/2d), cy = (int)Math.Round((upper+lower)/2d);
        if (count < 35 || count > 125 || Math.Abs(cx) > 5 || Math.Abs(cy) > 5 ||
            right-left < 9 || right-left > 15 || lower-upper < 9 || lower-upper > 15) return '?';
        // 箭头左弧和右上角有笔画，中央留空，右下角开口。
        int hollow=0, arc=0, head=0, gap=0;
        for (int y=upper; y<=lower; y++)
        for (int x=left; x<=right; x++)
        {
            if (!shape[x+13,y+11]) continue;
            if (Math.Abs(x-cx) <= 2 && Math.Abs(y-cy) <= 2) hollow++;
            if (x <= cx-3 && Math.Abs(y-cy) <= 2) arc++;
            if (x > cx+3 && y < cy) head++;
            if (x > cx+3 && y >= cy) gap++;
        }
        if (hollow > 7 || arc < 4 || head < 4 || gap > 8 || head <= gap) return '?';
        return ready ? '1' : '0';
    }

    static string ButtonCodes(Bitmap image, int basis, int top, bool four)
    {
        if (four)
            return new string(new char[] {RerollButton(image, basis, top, -1.5),
                RerollButton(image, basis, top, -.5), RerollButton(image, basis, top, .5),
                RerollButton(image, basis, top, 1.5)});
        return new string(new char[] {RerollButton(image, basis, top, -1),
            RerollButton(image, basis, top, 0), RerollButton(image, basis, top, 1)});
    }

    static string ReviewScreen(Bitmap image, Rectangle band, int basis, int top, int square, IntPtr window)
    {
        using (var strip = image.Clone(band, PixelFormat.Format32bppRgb))
        {
            string first = Recognize(strip, true);
            if (window != IntPtr.Zero && window != GetForegroundWindow()) return "-";
            if (first.Length == 0 || first.StartsWith("!") || first.Contains("\u0001")) return first;
            bool four;
            string retry = ReviewCard(strip, first, out four);
            if (four && window != IntPtr.Zero)
            {
                var origin = new System.Drawing.Point();
                if (!ClientToScreen(window, ref origin)) return retry;
                Rect r;
                if (!GetClientRect(window, out r) ||
                    !ButtonsVisible(window, origin.X + r.Right/2, origin.Y + (r.Bottom-basis)/2, basis, true))
                    return retry;
            }
            // 只在同帧复读的第二条响应末尾追加状态，保留原始首读、碎片及测试接口。
            string buttons = ButtonCodes(image, basis, top, four);
            string unknown = four ? "????" : "???";
            // 竖屏录像可能仅保留了居中方形游戏画面。备选比例要求三个图标均验证通过。
            if (buttons == unknown && square > basis)
            {
                string alt = ButtonCodes(image, square, top+(basis-square)/2, four);
                if (!alt.Contains("?")) buttons = alt;
            }
            return buttons == unknown ? retry : retry + "\u0006" + buttons;
        }
    }

    // 对局 UI 按高度缩放。极窄窗口中以能容纳商店全宽的居中区域为界。
    static int LayoutHeight(int width, int height)
    {
        return Math.Min(height, width * 100 / 118);
    }

    static Rectangle Band(int width, int height, string area)
    {
        int basis = LayoutHeight(width, height);
        int offset = (height - basis) / 2;
        if (area == "shop-fast")
        {
            int left = Math.Max(0, width / 2 - basis * 58 / 100);
            return new Rectangle(left, offset + basis * 8 / 100,
                                 Math.Min(width-left, basis * 70 / 100), basis * 37 / 100);
        }
        bool cards = area == "scan" || area == "scan-review";
        int w = Math.Min(width * (cards ? 84 : 70) / 100, basis * (cards ? 148 : 124) / 100);
        w = Math.Max(w, basis * 110 / 100);
        int h = Math.Min(basis * (cards ? 30 : 36) / 100, w * 45 / 100);
        int y = offset + basis * (cards ? 33 : area == "shop" ? 5 : 58) / 100;
        return new Rectangle((width - w) / 2, y, w, h);
    }

    // 无 OCR、无模板文件。逐行稀疏检查金色上框、青色选中线和搜索框上沿。
    // 形状不完整、暗场或遮挡返回未知，避免一次漏读就关闭商店提示。
    static string FastShop(Bitmap frame, Rectangle band, int gameHeight)
    {
        if (gameHeight < 180 || band.Width < 100) return "-";
        const int columns = 48;
        int rows = band.Height;
        var top = new int[rows];
        var active = new int[rows];
        var search = new int[rows];
        var dark = new int[rows+1];
        int visible = 0, lowest = 255, highest = 0, longest = 0;
        var data = frame.LockBits(band, ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
        try
        {
            for (int y = 0; y < rows; y++)
            {
                int teal = 0;
                var row = IntPtr.Add(data.Scan0, y * data.Stride);
                for (int i = 0; i < columns; i++)
                {
                    int x = (2*i+1) * band.Width / (2*columns);
                    int pixel = Marshal.ReadInt32(row, x*4);
                    int r = (pixel >> 16) & 255, g = (pixel >> 8) & 255, b = pixel & 255;
                    int light = (r + 2*g + b) / 4;
                    if (light > 18) visible++;
                    if (light < lowest) lowest = light;
                    if (light > highest) highest = light;
                    if (r < 40 && g > r+7 && b > r+10 && g < 125 && b < 140) teal++;
                    if (r >= 80 && r <= 185 && g >= 56 && r-g >= 5 && g-b >= 6 && r-b >= 20) top[y]++;
                    if (r < 115 && g > 100 && b > 100 && g-r > 65 && b-r > 65) active[y]++;
                    if (r >= 45 && r < 155 && r-g >= -3 && g-b >= 4 && r-b >= 12) search[y]++;
                }
                dark[y+1] = dark[y] + (teal >= 28 ? 1 : 0);
                longest = Math.Max(longest, top[y]);
            }
        }
        finally { frame.UnlockBits(data); }
        for (int y = 0; y < rows; y++)
        {
            if (top[y] < 29) continue;
            int end = Math.Min(rows-1, y + gameHeight*7/100);
            for (int a = y + gameHeight*25/1000; a <= end; a++)
            {
                if (active[a] < 4 || active[a] > 22) continue;
                int gap = a-y;
                for (int s = a + gap/4; s <= a + gap/2 && s < rows; s++)
                    if (search[s] >= 19 && dark[s]-dark[y] >= (s-y)*2/3) return "1";
            }
        }
        // 黄褐色地形也可能接近边框色，只有同时残留深青底板才视为疑似商店。
        if (visible < rows*columns/4 || highest-lowest < 35 ||
            dark[rows] > rows/10 || (longest >= 19 && dark[rows] > rows/50)) return "-";
        return "0";
    }

    // 局部复读只能在本帧的 using 作用域内发起。先交给 Python 词库判断是否
    // 缺少一张，收到 done 直接释放本帧；不保留跨帧缓存，也不再截一次屏。
    static string ReviewCard(Bitmap frame, string first)
    {
        bool four;
        return ReviewCard(frame, first, out four);
    }

    static string ReviewCard(Bitmap frame, string first, out bool four)
    {
        four = false;
        if (first.Length == 0 || first.StartsWith("!") || first.Contains("\u0001")) return first;
        Console.WriteLine("\u0002" + first);
        string reply = Console.ReadLine();
        if (reply == null || reply == "done") return "";
        string[] fields = reply.Split(' ');
        four = fields[0] == "four";
        if (four && fields.Length == 1) return "";
        int cx, cy, w, h;
        bool bonus = fields.Length == 7 && fields[6] == "bonus";
        if (bonus) Array.Resize(ref fields, 6);
        if (fields.Length == 2 && fields[0] == "titles" && int.TryParse(fields[1], out cy)
            && cy >= 0 && cy <= 576)
            return ReviewArea(frame, 640, cy, 960, 46, true) + "\u0008"
                 + ReviewArea(frame, 640, cy+2, 960, 46, true);
        if ((fields.Length != 5 && fields.Length != 6) || (!four && fields[0] != "retry") ||
            !int.TryParse(fields[1], out cx) || !int.TryParse(fields[2], out cy) ||
            !int.TryParse(fields[3], out w) || !int.TryParse(fields[4], out h) ||
            cx < 120 || cx > 1160 || cy < 0 || cy > 576 ||
            w < 150 || w > 320 || h < 20 || h > 96) return "";
        string title = ReviewArea(frame, cx, cy, w, h);
        // 刷新后的第三张可能与首次识别的明暗、字号不同。只重读缺失卡的
        // 标题，使用反色灰阶和独立缩放，所有结果仍来自同一帧。
        if (fields.Length == 5 || fields[5] == "body")
            title += "\u0007" + ReviewArea(frame, cx, cy, w, h, true);
        if (fields.Length == 5) return title;
        if (fields[5] == "body")
        {
            // 同一张已截取的画面中，仅复核缺失标题下方的效果文字。
            int top = cy + h - 2;
            int span = Math.Min(w/2 - 2, (h-6)*4);
            return title + "\u0004" + ReviewArea(frame, cx, top + span/2, w, span, true);
        }
        int other;
        if (int.TryParse(fields[5], out other) && other >= 120 && other <= 1160 && Math.Abs(other-cx) >= 180)
        {
            if (four) return title + "\u0007" + ReviewArea(frame, cx, cy, w, h, true)
                 + "\u0005" + ReviewArea(frame, other, cy, w, h)
                 + "\u0007" + ReviewArea(frame, other, cy, w, h, true);
            if (!bonus) return title + "\u0005" + ReviewArea(frame, other, cy, w, h);
            // 同一帧内将反色卡位和略偏移的标题行分开返回，供上层按字框核对。
            return title + "\u0007" + ReviewArea(frame, cx, cy, w, h, true)
                 + "\u0005" + ReviewArea(frame, other, cy, w, h)
                 + "\u0007" + ReviewArea(frame, other, cy, w, h, true)
                 + "\u0008" + ReviewArea(frame, 640, cy+2, 960, 46, true);
        }
        return title;
    }

    static string ReviewArea(Bitmap frame, int cx, int cy, int w, int h, bool body = false)
    {
        double scale = frame.Width / 1280d;
        var bounds = Rectangle.FromLTRB(
            (int)Math.Floor((cx - w/2d)*scale), (int)Math.Floor((cy - h/2d)*scale),
            (int)Math.Ceiling((cx + w/2d)*scale), (int)Math.Ceiling((cy + h/2d)*scale));
        bounds.Intersect(new Rectangle(0,0,frame.Width,frame.Height));
        if (bounds.Width < 100 || bounds.Height < 12) return "";
        using (var crop = frame.Clone(bounds, PixelFormat.Format32bppRgb))
        {
            string second = Recognize(crop, true, true, frame.Width, bounds.X, bounds.Y, body);
            return second.StartsWith("!") ? "" : second;
        }
    }

    // Windows 中文 OCR 容易整块漏掉单个短词。仅当整条复读区域内的亮字
    // 紧凑、居中，且外侧没有其他笔画时，才把同一个短词水平排三份送入 OCR。
    static int RepeatShortTitle(ref byte[] pixels, ref int width, int height, out int start)
    {
        start = 0;
        int x0 = width, x1 = -1, y0 = height, y1 = -1, hits = 0;
        for (int y=0; y<height; y++)
        for (int x=0; x<width; x++)
        {
            if (pixels[(y*width+x)*4] <= 175) continue;
            x0 = Math.Min(x0,x); x1 = Math.Max(x1,x);
            y0 = Math.Min(y0,y); y1 = Math.Max(y1,y);
            hits++;
        }
        int w = x1-x0+1, h = y1-y0+1;
        if (h < 18 || h < height*.25 || h > height*.7 ||
            w < 1.1*h || w > 2.44*h || hits < .1*w*h ||
            Math.Abs(x0+x1+1-width) > h || Math.Abs(y0+y1+1-height) > .66*h) return 0;
        int tile = w+2*(h/2);
        start = x0-h/2;
        if (start < 1 || start+tile >= width || tile*3 < height*2) return 0;
        var strip = new byte[3*tile*height*4];
        for (int y=0; y<height; y++)
        for (int i=0; i<3; i++)
            System.Buffer.BlockCopy(pixels, (y*width+start)*4, strip, (y*3+i)*tile*4, tile*4);
        width = tile*3;
        pixels = strip;
        return tile;
    }

    static OcrEngine engine;
    static string Recognize(Bitmap region, bool cards, bool fullSize = false,
                            int parentWidth = 0, int left = 0, int top = 0, bool body = false)
    {
        if (engine == null)
        {
            engine = OcrEngine.TryCreateFromLanguage(new Language("zh-Hans"));
            if (engine == null) return "!中文 OCR 语言包未安装";
        }
        // 4K 的小号卡片标题缩至 1536 宽会丢笔画。坐标仍统一按 1280 宽归一化。
        int width = fullSize ? region.Width : cards ? (region.Width > 2560 ? 2176 : 1536) : 2048;
        // 900p 及以下的卡片带通常只有 12–16 px 汉字。放大到基准宽度的
        // 两倍再送入中文识别，保留归一化坐标和局部复读的原始像素。
        bool smallCards = cards && !fullSize && region.Height <= 270 && region.Width <= 1344;
        bool tinyShop = !cards && !fullSize && region.Height <= 224;
        if (smallCards || tinyShop) width = 2560;
        // 只放大缺失的标题框，坐标回到原图的 1280 宽坐标系。
        if (parentWidth != 0) width = (int)Math.Round(region.Width * Math.Max(1d,
            (body && parentWidth < 2500 ? 4608d : 3200d) / parentWidth));
        double origin = 1280d / (parentWidth == 0 ? region.Width : parentWidth);
        double unit = parentWidth == 0 ? 1280d / width : origin * region.Width / width;
        int height = width * region.Height / region.Width;
        if (height < 24 || height > width / 2) return "";
        byte[] pixels = new byte[width * height * 4];
        using (var raster = new Bitmap(width, height, PixelFormat.Format32bppRgb))
        {
            using (var g = Graphics.FromImage(raster))
            {
                g.InterpolationMode = (smallCards || tinyShop || body) ? InterpolationMode.HighQualityBicubic
                                                 : InterpolationMode.HighQualityBilinear;
                g.DrawImage(region, 0, 0, width, height);
            }
            var data = raster.LockBits(new Rectangle(0,0,width,height),
                                       ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            try { Marshal.Copy(data.Scan0, pixels, 0, pixels.Length); }
            finally { raster.UnlockBits(data); }
        }
        // 小字浅色细笔画改用亮底深字，保留灰阶抗锯齿。局部复读仍用原有高亮门槛。
        int tile = 0, start = 0;
        if (smallCards || tinyShop || parentWidth != 0)
        {
            for (int i = 0; i < pixels.Length; i += 4)
            {
                int light = (pixels[i] + 2 * pixels[i+1] + pixels[i+2]) / 4;
                byte value = (smallCards || tinyShop || body)
                    ? (byte)(255 - Math.Min(255, Math.Max(0, (light - (tinyShop ? 64 : 90)) * 2)))
                    : (byte)Math.Min(255, Math.Max(0, (light - 130) * 3));
                pixels[i] = pixels[i+1] = pixels[i+2] = value;
            }
            if (parentWidth != 0 && !body) tile = RepeatShortTitle(ref pixels, ref width, height, out start);
        }
        using (var writer = new DataWriter())
        {
            writer.WriteBytes(pixels);
            using (var frame = SoftwareBitmap.CreateCopyFromBuffer(
                writer.DetachBuffer(), BitmapPixelFormat.Bgra8, width, height, BitmapAlphaMode.Ignore))
            {
                var pending = engine.RecognizeAsync(frame);
                var clock = Stopwatch.StartNew();
                while (pending.Status == AsyncStatus.Started)
                {
                    if (clock.ElapsedMilliseconds > 1500)
                    {
                        pending.Cancel();
                        return "!OCR 超时";
                    }
                    Thread.Sleep(8);
                }
                var tokens = new StringBuilder();
                var copies = tile > 0 ? new string[] { "", "", "" } : null;
                foreach (var line in pending.GetResults().Lines)
                foreach (var word in line.Words)
                {
                    var box = word.BoundingRect;
                    double x = box.X;
                    if (tile > 0)
                    {
                        int index = (int)(x/tile);
                        if (index < 0 || index > 2 || x+box.Width > (index+1)*tile) return "";
                        copies[index] += word.Text;
                        if (index != 1) continue;
                        x += start-tile;
                    }
                    tokens.Append((int)(left * origin + x * unit)).Append(',').Append((int)(top * origin + box.Y * unit)).Append(',')
                          .Append((int)(box.Width * unit)).Append(',').Append((int)(box.Height * unit)).Append(',')
                          .Append(word.Text.Replace("\r","").Replace("\n","").Replace("\t","")).Append('\t');
                }
                string result = tokens.ToString();
                if (tile > 0)
                    return copies[0].Length == 2 && copies[0] == copies[1] && copies[0] == copies[2]
                        ? "\u0003" + result : "";
                // 只在碎片卡上复读原尺寸的数字，防止缩放丢掉小数点。
                if (cards && !fullSize && region.Width > width && region.Width <= 4096 &&
                    result.IndexOf("碎", StringComparison.Ordinal) >= 0 &&
                    result.IndexOf("片", StringComparison.Ordinal) >= 0)
                {
                    string detail = Recognize(region, true, true);
                    if (!detail.StartsWith("!") && detail.IndexOf("碎", StringComparison.Ordinal) >= 0)
                        return result + "\u0001" + detail;
                }
                return result;
            }
        }
    }

    static void Main(string[] args)
    {
        SetProcessDpiAwarenessContext(new IntPtr(-4)); // Per-monitor v2
        Console.OutputEncoding = new UTF8Encoding(false);
        bool fastFixture = args.Length == 1 && args[0] == "--fixture-shop-fast";
        bool reviewFixture = args.Length == 1 && args[0] == "--fixture-review";
        bool screenFixture = args.Length == 1 && (args[0] == "--fixture-screen-review" ||
                             args[0] == "--fixture-screen-shop" || args[0] == "--fixture-screen-buttons");
        bool fixture = screenFixture || fastFixture || reviewFixture || (args.Length == 1 && (args[0] == "--fixture" || args[0] == "--fixture-shop"));
        string request;
        while ((request = Console.ReadLine()) != null)
        {
            try
            {
                // 离线单测专用，接收内存生成的图卡，禁止此模式下截屏。
                if (fixture)
                {
                    using (var stream = new MemoryStream(Convert.FromBase64String(request)))
                    using (var bitmap = new Bitmap(stream))
                    {
                        int w = bitmap.Width, h = bitmap.Height;
                        if (fastFixture)
                            Console.WriteLine(FastShop(bitmap, Band(w, h, "shop-fast"), LayoutHeight(w, h)));
                        else if (screenFixture)
                        {
                            string area = args[0].Substring("--fixture-screen-".Length);
                            bool cards = area == "review";
                            Rectangle band = Band(w, h, cards ? "scan-review" : area);
                            int basis = LayoutHeight(w, h);
                            if (cards) Console.WriteLine(ReviewScreen(bitmap, band, basis, (h-basis)/2, Math.Min(w,h), IntPtr.Zero));
                            else using (var strip = bitmap.Clone(band, PixelFormat.Format32bppRgb))
                                Console.WriteLine(Recognize(strip, false));
                        }
                        else Console.WriteLine(reviewFixture ? ReviewCard(bitmap, Recognize(bitmap, true))
                                                            : Recognize(bitmap, args[0] == "--fixture"));
                    }
                }
                else Console.WriteLine(request == "scan" || request == "scan-review" || request == "shop" || request == "buttons" || request == "shop-fast"
                                       ? Scan(request) : "-");
            }
            catch (Exception ex) { Console.WriteLine("!" + ex.GetType().Name); }
        }
    }
}
