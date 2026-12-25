using System;
using System.IO;
using System.Net;
using System.Text;

namespace EquationEditor.WordAddIn
{
    /// <summary>Prepared files returned by the local Formularly automation service.</summary>
    internal sealed class PreparedEquation
    {
        public bool Ok;
        public string Error = "";
        public string Action = "";
        public string Id = "";
        public int Rev;
        public bool Inline;
        public bool Display;
        public bool Numbered;
        public string AltText = "";
        public string MetaXmlPath = "";
        public string SvgPath = "";
        public string PngPath = "";
        public string PayloadJsonPath = "";
        public string FlatOpcPath = "";
        public string OmmlPath = "";
        public string SessionDir = "";
        public double WidthPt;
        public double HeightPt;
        public double BaselinePt;
        public int PositionHalfPoints;
    }

    /// <summary>Talk to the local Formularly service using the key=value manifest.</summary>
    internal sealed class FormularlyClient
    {
        public const string Protocol = "formularly-word/1";
        public const string PrepareEndpoint = "/api/automation/prepare";
        public const string ResolveEndpoint = "/api/automation/resolve-selection";
        public const string ToOmmlEndpoint = "/api/automation/to-omml";
        public const string StageEndpoint = "/api/automation/stage";
        public const string TakeEndpoint = "/api/automation/take";
        public const string HealthEndpoint = "/api/automation/health";

        private readonly Func<string> _baseUrl;
        private readonly string _tempFolder;

        public FormularlyClient(Func<string> baseUrl)
        {
            _baseUrl = baseUrl;
            _tempFolder = Path.Combine(Path.GetTempPath(), "formularly-word");
            Directory.CreateDirectory(_tempFolder);
        }

        public string TempFile(string name)
        {
            Directory.CreateDirectory(_tempFolder);
            return Path.Combine(_tempFolder, name);
        }

        public static string ManifestValue(string manifest, string key)
        {
            if (string.IsNullOrEmpty(manifest)) return "";
            string text = manifest.Replace("\r\n", "\n").Replace('\r', '\n');
            string[] lines = text.Split('\n');
            string prefix = key + "=";
            foreach (string line in lines)
            {
                if (line.StartsWith(prefix, StringComparison.Ordinal))
                    return line.Substring(prefix.Length).Trim();
            }
            return "";
        }

        public static bool ManifestOk(string manifest)
        {
            if (string.IsNullOrEmpty(manifest)) return false;
            string text = manifest.Replace("\r\n", "\n").Replace('\r', '\n');
            if (!text.StartsWith(Protocol + "\n", StringComparison.Ordinal)) return false;
            return ManifestValue(manifest, "ok") == "1";
        }

        public static bool ManifestBool(string manifest, string key)
        {
            string value = ManifestValue(manifest, key).ToLowerInvariant();
            return value == "1" || value == "true" || value == "yes";
        }

        public static string JsonEscape(string text)
        {
            if (text == null) return "";
            var sb = new StringBuilder(text.Length + 8);
            foreach (char ch in text)
            {
                switch (ch)
                {
                    case '\\': sb.Append("\\\\"); break;
                    case '"': sb.Append("\\\""); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (ch < 32) sb.Append("\\u").Append(((int)ch).ToString("x4"));
                        else sb.Append(ch);
                        break;
                }
            }
            return sb.ToString();
        }

        public string Post(string endpoint, string json)
        {
            string url = _baseUrl().TrimEnd('/') + endpoint;
            byte[] data = Encoding.UTF8.GetBytes(json ?? "{}");
            var request = (HttpWebRequest)WebRequest.Create(url);
            request.Method = "POST";
            request.ContentType = "application/json; charset=utf-8";
            request.Timeout = 60000;
            request.ReadWriteTimeout = 60000;
            try
            {
                using (Stream stream = request.GetRequestStream())
                    stream.Write(data, 0, data.Length);
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                    return reader.ReadToEnd();
            }
            catch (WebException ex)
            {
                string message = (ex.Message ?? "service error").Replace("\r", " ").Replace("\n", " ");
                if (ex.Status == WebExceptionStatus.ConnectFailure ||
                    ex.Status == WebExceptionStatus.Timeout ||
                    ex.Status == WebExceptionStatus.NameResolutionFailure)
                {
                    message = "Formularly is not reachable at " + _baseUrl().TrimEnd('/') +
                        ". Start the local automation service and try again; the document was not changed.";
                }
                return "formularly-word/1\nok=0\nerror=" + message;
            }
        }

        public string Take(string host = "word", string slot = "default")
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"take\",\"host\":\"" +
                JsonEscape(host) + "\",\"slot\":\"" + JsonEscape(slot) + "\"}";
            return Post(TakeEndpoint, body);
        }

        public string Prepare(string payloadJson, string action, bool numbered,
            double? fontSizePt, string color)
        {
            if (string.IsNullOrWhiteSpace(payloadJson))
                return "formularly-word/1\nok=0\nerror=empty payload";
            var options = new StringBuilder();
            options.Append("\"host\":\"word\",\"numbered\":").Append(numbered ? "true" : "false");
            if (fontSizePt.HasValue)
                options.Append(",\"font_size_pt\":").Append(fontSizePt.Value.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture));
            if (!string.IsNullOrEmpty(color))
                options.Append(",\"color\":\"").Append(JsonEscape(color)).Append("\"");
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"" + JsonEscape(action) +
                "\",\"payload\":" + payloadJson + ",\"options\":{" + options + "},\"include_flatopc\":false}";
            return Post(PrepareEndpoint, body);
        }

        public string Resolve(string altText, string customXmlPath, string openXmlPath, string eqId)
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"resolve-selection\"" +
                ",\"alt_text\":\"" + JsonEscape(altText ?? "") + "\"" +
                ",\"eq_id\":\"" + JsonEscape(eqId ?? "") + "\"" +
                ",\"custom_xml_path\":\"" + JsonEscape(customXmlPath ?? "") + "\"" +
                ",\"word_openxml_path\":\"" + JsonEscape(openXmlPath ?? "") + "\"}";
            return Post(ResolveEndpoint, body);
        }

        public string ToOmml(string payloadJson, bool display)
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"to-omml\",\"payload\":" +
                payloadJson + ",\"display\":" + (display ? "true" : "false") + "}";
            return Post(ToOmmlEndpoint, body);
        }

        public static PreparedEquation ParsePrepared(string manifest)
        {
            var prepared = new PreparedEquation();
            prepared.Ok = ManifestOk(manifest);
            prepared.Error = ManifestValue(manifest, "error");
            prepared.Action = ManifestValue(manifest, "action");
            prepared.Id = ManifestValue(manifest, "id");
            int.TryParse(ManifestValue(manifest, "rev"), out prepared.Rev);
            prepared.Inline = ManifestBool(manifest, "inline");
            prepared.Display = ManifestBool(manifest, "display");
            prepared.Numbered = ManifestBool(manifest, "numbered");
            prepared.AltText = ManifestValue(manifest, "alt_text");
            prepared.MetaXmlPath = ManifestValue(manifest, "meta_xml");
            prepared.SvgPath = ManifestValue(manifest, "svg");
            prepared.PngPath = ManifestValue(manifest, "png");
            prepared.PayloadJsonPath = ManifestValue(manifest, "payload_json");
            prepared.FlatOpcPath = ManifestValue(manifest, "flatopc");
            prepared.OmmlPath = ManifestValue(manifest, "omml");
            prepared.SessionDir = ManifestValue(manifest, "session_dir");
            double.TryParse(ManifestValue(manifest, "width_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.WidthPt);
            double.TryParse(ManifestValue(manifest, "height_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.HeightPt);
            double.TryParse(ManifestValue(manifest, "baseline_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.BaselinePt);
            int.TryParse(ManifestValue(manifest, "position_half_points"), out prepared.PositionHalfPoints);
            return prepared;
        }
    }
}
