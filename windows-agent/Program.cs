using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

class Program {
 [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
 struct CREDENTIAL { public UInt32 Flags,Type; public string TargetName,Comment; public long LastWritten; public UInt32 CredentialBlobSize; public IntPtr CredentialBlob; public UInt32 Persist,AttributeCount; public IntPtr Attributes; public string TargetAlias,UserName; }
 [DllImport("Advapi32.dll", EntryPoint="CredWriteW", CharSet=CharSet.Unicode, SetLastError=true)] static extern bool CredWrite(ref CREDENTIAL c, UInt32 flags);
 [DllImport("Advapi32.dll", EntryPoint="CredDeleteW", CharSet=CharSet.Unicode, SetLastError=true)] static extern bool CredDelete(string target, UInt32 type, UInt32 flags);
 static string Q(Uri u,string n){foreach(var p in u.Query.TrimStart('?').Split('&')){var a=p.Split(new[]{'='},2);if(a.Length==2&&Uri.UnescapeDataString(a[0])==n)return Uri.UnescapeDataString(a[1]);}return null;}
 static Dictionary<string,object> Post(string url,string json){var b=Encoding.UTF8.GetBytes(json);var r=(HttpWebRequest)WebRequest.Create(url);r.Method="POST";r.ContentType="application/json";r.ContentLength=b.Length;r.Timeout=20000;using(var s=r.GetRequestStream())s.Write(b,0,b.Length);using(var x=(HttpWebResponse)r.GetResponse())using(var sr=new StreamReader(x.GetResponseStream()))return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(sr.ReadToEnd());}
 [STAThread] static void Main(string[] args){string target=null;try{
  var u=new Uri(args[0]);string id=Q(u,"ticket_id"),token=Q(u,"token"),api=Q(u,"api");int tid;
  Uri baseUri;if(u.Scheme!="ithelpdesk"||!Int32.TryParse(id,out tid)||String.IsNullOrEmpty(token)||!Uri.TryCreate(api,UriKind.Absolute,out baseUri)||baseUri.Scheme!="http")throw new Exception("启动链接无效或已过期。");
  string json=new JavaScriptSerializer().Serialize(new Dictionary<string,string>{{"launch_token",token}});
  var d=Post(baseUri.ToString().TrimEnd('/')+"/api/v1/remote/connect/"+tid,json);
  string ip=Convert.ToString(d["device_ip"]),user=Convert.ToString(d["device_username"]),domain=Convert.ToString(d["device_domain"]),pwd=Convert.ToString(d["device_password"]);
  System.Net.IPAddress parsed;if(!System.Net.IPAddress.TryParse(ip,out parsed))throw new Exception("设备 IP 格式无效。");
  target="TERMSRV/"+ip;IntPtr blob=Marshal.StringToCoTaskMemUni(pwd);
  try{var c=new CREDENTIAL();c.Type=2;c.TargetName=target;c.CredentialBlob=blob;c.CredentialBlobSize=(UInt32)Encoding.Unicode.GetByteCount(pwd);c.Persist=1;c.UserName=String.IsNullOrWhiteSpace(domain)?user:domain+"\\"+user;if(!CredWrite(ref c,0))throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());}
  finally{Marshal.ZeroFreeCoTaskMemUnicode(blob);pwd=null;}
  var p=Process.Start(new ProcessStartInfo("mstsc.exe","/v:"+ip){UseShellExecute=true});if(p==null)throw new Exception("无法启动 mstsc.exe。");p.WaitForExit();CredDelete(target,2,0);
 }catch(Exception e){if(target!=null)CredDelete(target,2,0);MessageBox.Show(e.Message,"IT Helpdesk 远程桌面");}}
}