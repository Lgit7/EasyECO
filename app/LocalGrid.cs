using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
class Plan {
 const double h=.16;
 static int W,H,N;
 static double gap,edge,viaPenalty;
 static int[] heap,where;
 static double[] weights;
 static int size;
 static void Put(int p,double score){
   int i=where[p];if(i==0)i=++size;
   weights[p]=score;
   while(i>1 && weights[heap[i/2]]>score){heap[i]=heap[i/2];where[heap[i]]=i;i/=2;}
   heap[i]=p;where[p]=i;
 }
 static int Pop(){
   int p=heap[1],q=heap[size--],i=1;where[p]=0;
   if(size==0)return p;
   while(2*i<=size){
     int j=2*i;
     if(j<size && weights[heap[j+1]]<weights[heap[j]])j++;
     if(weights[q]<=weights[heap[j]])break;
     heap[i]=heap[j];where[heap[i]]=i;i=j;
   }
   heap[i]=q;where[q]=i;return p;
 }
 static double[] clear ,hole,cost;
 static int[] prev, dx={1,1,0,-1,-1,-1,0,1},dy={0,1,1,1,0,-1,-1,-1};
 static int X(int p){return p%W;}static int Y(int p){return (p%N)/W;}
 static int Id(double x,double y){return (int)Math.Round(x/h)+W*(int)Math.Round(y/h);}
 static void Mark(double a,double b,double c,double d,int layers,double radius,bool rect,bool own){
 double u=c-a,v=d-b;
 for(int y=Math.Max(0,(int)((Math.Min(b,d)-1)/h));y<=Math.Min(H-1,(int)((Math.Max(b,d)+1)/h));y++)
 for(int x=Math.Max(0,(int)((Math.Min(a,c)-1)/h));x<=Math.Min(W-1,(int)((Math.Max(a,c)+1)/h));x++){
 int p=y*W+x;double s=x*h-a,t=y*h-b;
 if(rect){s=Math.Max(0,Math.Max(-s,s-u));t=Math.Max(0,Math.Max(-t,t-v));}
 else {double f=Math.Min(1,Math.Max(0,(s*u+t*v)/(u*u+v*v+1e-20)));s-=f*u;t-=f*v;}
 double z=Math.Sqrt(s*s+t*t)-radius;
 hole[p]=Math.Min(hole[p],z);
 if(!own){if((layers&1)>0)clear[p]=Math.Min(clear[p],z);if((layers&2)>0)clear[p+N]=Math.Min(clear[p+N],z);}
 }}
 static List<int> Search(int a,int b,int al,int bl,double w,int allowed){
 if(allowed<1||allowed>3)throw new ArgumentException("route layer mask");
 al&=allowed;bl&=allowed;if(al==0||bl==0)return null;
 size=0;Array.Clear(where,0,where.Length);
 for(int i=0;i<2*N;i++)cost[i]=1e8;
 for(int i=0;i<2;i++)if((al&(1<<i))!=0){int p=a+i*N;cost[p]=0;prev[p]=-1;Put(p,0);}
 while(size>0){
 int p=Pop();
 if(p%N==b && (bl&(1<<(p/N)))!=0){var result=new List<int>();while(p>=0){result.Add(p);p=prev[p];}result.Reverse();return result;}
 int z=prev[p];int last=z<0?0:p-z;
 for(int k=0;k<9;k++){
 int r=k==8?(p+N)%(2*N):p+dx[k]+W*dy[k];
 if(r<0||r>=2*N||(allowed&(1<<(r/N)))==0)continue;
 if(k!=8&&(r/N!=p/N||Math.Abs(X(r)-X(p))>1||Math.Abs(Y(r)-Y(p))>1))continue;
 if(Math.Min(Math.Min(X(r),W-1-X(r)),Math.Min(Y(r),H-1-Y(r)))*h<edge+(k==8?.305:w)+.12||clear[r]<w+gap+.0236)continue;
 double g=cost[p];
 if(k==8){if(hole[r%N]<.305+gap+.023)continue;g+=viaPenalty;}
 else{if(last!=0&&Math.Abs(last)!=N&&last!=r-p){
 if((X(p)-X(z))*dx[k]+(Y(p)-Y(z))*dy[k]<=0)continue;g+=2.7;}
 g+=((k%2)==0?1:1.4142)*(r>=N?1.14:1)+(clear[r]<w+gap+.0876?.22:0);}
 if(g>=cost[r])continue;cost[r]=g;prev[r]=p;
 int xx=Math.Abs(X(r)-X(b)),yy=Math.Abs(Y(r)-Y(b));
 Put(r,g+1.04*(Math.Max(xx,yy)+.4142*Math.Min(xx,yy)));
 }}
 return null;}
 public static void Main(){
 System.Threading.Thread.CurrentThread.CurrentCulture=System.Globalization.CultureInfo.InvariantCulture;
 string line;
 var rows=new List<double[]>();
 while((line=Console.ReadLine())!=null)rows.Add(line.Split(' ').Select(double.Parse).ToArray());
 var cfg=rows[0];rows.RemoveAt(0);
 W=(int)cfg[0];H=(int)cfg[1];N=checked(W*H);gap=cfg[2];edge=cfg[3];viaPenalty=cfg[4];
 if(W<6||H<6||N>2000000)throw new ArgumentException("grid size");
 clear=new double[N*2];hole=new double[N];cost=new double[N*2];prev=new int[N*2];
 heap=new int[N*2+1];where=new int[N*2];weights=new double[N*2];
 var obs=rows.Where(l=>l[0]<1).ToList();
 foreach(var l in rows.Where(l=>l[0]==1)){
 for(int i=0;i<N;i++){clear[i]=clear[i+N]=hole[i]=99;}
 foreach(var o in obs)Mark(o[2],o[3],o[4],o[5],(int)o[6],o[7],o[0]==0,o[1]==l[1]||(o.Length>8&&o[8]==l[1]));
 var path=Search(Id(l[2],l[3]),Id(l[4],l[5]),(int)l[6],(int)l[7],l[8],l.Length>9?(int)l[9]:3);
 if(path==null||path.Count<2){Console.WriteLine("fail");continue;}
 var pts=new List<int>();
 for(int i=0;i<path.Count;i++)if(i==0||i==path.Count-1||2*path[i]!=path[i-1]+path[i+1])pts.Add(path[i]);
 Console.WriteLine(string.Join(" ",pts));
 for(int i=1;i<pts.Count;i++){int a=pts[i-1],b=pts[i];bool via=a/N!=b/N;
 obs.Add(new double[]{-1,l[1],X(a)*h,Y(a)*h,X(b)*h,Y(b)*h,via?3:1+a/N,via?.305:l[8]});}
 }}}
