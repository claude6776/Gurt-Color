// Minimal OpenFX host used by test_plugin.py. Reads cases.bin, writes out.bin and prints checks.
#include <windows.h>
#include <cmath>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#include <map>
#include <string>
#include <thread>
#include <vector>
#include <chrono>
#include <algorithm>
#include "ofxImageEffect.h"
#include "ofxMessage.h"
#include "ofxMultiThread.h"
using namespace std;
struct Val{int i=0;double d=0;string s;void*p=0;};struct PS{map<string,vector<Val>>m;Val&at(const char*k,int i){auto&v=m[k];if((int)v.size()<=i)v.resize(i+1);return v[i];}};
#define P(h) ((PS*)h)
OfxStatus sp(OfxPropertySetHandle h,const char*k,int i,void*v){P(h)->at(k,i).p=v;return 0;}OfxStatus ss(OfxPropertySetHandle h,const char*k,int i,const char*v){P(h)->at(k,i).s=v;return 0;}
OfxStatus sd(OfxPropertySetHandle h,const char*k,int i,double v){P(h)->at(k,i).d=v;return 0;}OfxStatus si(OfxPropertySetHandle h,const char*k,int i,int v){P(h)->at(k,i).i=v;return 0;}
#define G(n,T,f) OfxStatus n(OfxPropertySetHandle h,const char*k,int i,T*v){if(!P(h)->m.count(k))return kOfxStatErrUnknown;*v=f;return 0;}
G(gp,void*,P(h)->at(k,i).p) G(gs,char*,(char*)P(h)->at(k,i).s.c_str()) G(gd,double,P(h)->at(k,i).d) G(gi,int,P(h)->at(k,i).i)
OfxStatus gin(OfxPropertySetHandle h,const char*k,int n,int*v){for(int i=0;i<n;i++)v[i]=P(h)->at(k,i).i;return 0;}
OfxPropertySuiteV1 PSu={sp,ss,sd,si,0,0,0,0,gp,gs,gd,gi,0,0,0,gin,0,0};
struct Par{string type;PS p;double d=0;int i=0;string s;};
struct Eff{PS p;map<string,PS>clips;map<string,Par>par;vector<string>order;};Eff E;
int W,H;vector<float>src,dst;bool failGet=false,neg=false;int live=0;bool inChange=false;
OfxStatus eprop(OfxImageEffectHandle,OfxPropertySetHandle*h){*h=(OfxPropertySetHandle)&E.p;return 0;}OfxStatus eps(OfxImageEffectHandle,OfxParamSetHandle*h){*h=(OfxParamSetHandle)&E;return 0;}
OfxStatus cdef(OfxImageEffectHandle,const char*n,OfxPropertySetHandle*h){*h=(OfxPropertySetHandle)&E.clips[n];return 0;}OfxStatus cget(OfxImageEffectHandle,const char*n,OfxImageClipHandle*c,OfxPropertySetHandle*p){if(p)*p=(OfxPropertySetHandle)&E.clips[n];*c=(OfxImageClipHandle)&E.clips[n];return 0;}
OfxStatus cimg(OfxImageClipHandle c,OfxTime,const OfxRectD*,OfxPropertySetHandle*h){if(inChange&&failGet)return kOfxStatFailed;auto*q=new PS;live++;bool out=c==(OfxImageClipHandle)&E.clips["Output"];float*d=out?dst.data():src.data();int rb=W*16;if(neg){d+=(size_t)(H-1)*W*4;rb=-rb;}q->at(kOfxImagePropData,0).p=d;q->at(kOfxImagePropRowBytes,0).i=rb;int b[4]={0,0,W,H};for(int i=0;i<4;i++)q->at(kOfxImagePropBounds,i).i=b[i];q->at(kOfxImageEffectPropPixelDepth,0).s=kOfxBitDepthFloat;q->at(kOfxImageEffectPropComponents,0).s=kOfxImageComponentRGBA;*h=(OfxPropertySetHandle)q;return 0;}
OfxStatus crel(OfxPropertySetHandle h){delete P(h);live--;return 0;}int ab(OfxImageEffectHandle){return 0;}
OfxImageEffectSuiteV1 ESu={eprop,eps,cdef,cget,0,cimg,crel,0,ab};
OfxStatus pdef(OfxParamSetHandle,const char*t,const char*n,OfxPropertySetHandle*h){if(!E.par.count(n))E.order.push_back(n);E.par[n].type=t;*h=(OfxPropertySetHandle)&E.par[n].p;return 0;}
OfxStatus pget(OfxParamSetHandle,const char*n,OfxParamHandle*h,OfxPropertySetHandle*){if(!E.par.count(n)){printf("UNKNOWN PARAM %s\n",n);return kOfxStatErrUnknown;}*h=(OfxParamHandle)&E.par[n];return 0;}
OfxStatus pvt2(OfxParamHandle h,OfxTime t,...){va_list a;va_start(a,t);Par*p=(Par*)h;if(p->type==kOfxParamTypeDouble)*va_arg(a,double*)=p->d;else if(p->type==kOfxParamTypeString)*va_arg(a,char**)=(char*)p->s.c_str();else*va_arg(a,int*)=p->i;va_end(a);return 0;}
OfxStatus pset(OfxParamHandle h,...){va_list a;va_start(a,h);Par*p=(Par*)h;if(p->type==kOfxParamTypeDouble)p->d=va_arg(a,double);else if(p->type==kOfxParamTypeString)p->s=va_arg(a,char*);else p->i=va_arg(a,int);va_end(a);return 0;}
int edits=0;OfxStatus pb(OfxParamSetHandle,const char*){edits++;return 0;}OfxStatus pe(OfxParamSetHandle){edits--;return 0;}
OfxParameterSuiteV1 ASu;OfxStatus mt(OfxThreadFunctionV1 f,unsigned n,void*a){vector<thread>t;for(unsigned i=0;i<n;i++)t.emplace_back(f,i,n,a);for(auto&x:t)x.join();return 0;}OfxStatus nc(unsigned*n){*n=2;return 0;}
OfxMultiThreadSuiteV1 TSu={mt,nc};OfxStatus msg(void*,const char*,const char*,const char*f,...){va_list a;va_start(a,f);printf("MSG ");vprintf(f,a);puts("");va_end(a);return 0;}OfxMessageSuiteV1 MSu={msg};
const void*fs(OfxPropertySetHandle,const char*n,int){string s=n;return s==kOfxPropertySuite?(void*)&PSu:s==kOfxImageEffectSuite?(void*)&ESu:s==kOfxParameterSuite?(void*)&ASu:s==kOfxMultiThreadSuite?(void*)&TSu:s==kOfxMessageSuite?(void*)&MSu:nullptr;}
OfxPlugin*pl;auto X=(OfxImageEffectHandle)&E;
int act(const char*a,PS*in=0){return pl->mainEntry(a,X,(OfxPropertySetHandle)in,0);}
int rend(){PS a;a.at(kOfxPropTime,0).d=5;int b[4]={0,0,W,H};for(int i=0;i<4;i++)a.at(kOfxImageEffectPropRenderWindow,i).i=b[i];return act(kOfxImageEffectActionRender,&a);}
int press(const char*n){PS a;a.at(kOfxPropTime,0).d=5;a.at(kOfxPropName,0).s=n;a.at(kOfxPropChangeReason,0).s=kOfxChangeUserEdited;inChange=true;int r=act(kOfxActionInstanceChanged,&a);inChange=false;return r;}
void show(const char*t){printf("%s look %d bal",t,E.par["look"].i);for(auto n:{"balBlack","balRed","balGreen","balBlue","balGamma"})printf(" %.5f",E.par[n].d);puts("");}
int main(){setvbuf(stdout,0,_IONBF,0);ASu={};ASu.paramDefine=pdef;ASu.paramGetHandle=pget;ASu.paramGetValueAtTime=pvt2;ASu.paramSetValue=pset;ASu.paramEditBegin=pb;ASu.paramEditEnd=pe;
 HMODULE m=LoadLibraryA("GurtColor.ofx");if(!m){puts("LOAD FAIL");return 1;}auto np=(int(*)())GetProcAddress(m,"OfxGetNumberOfPlugins");auto gp_=(OfxPlugin*(*)(int))GetProcAddress(m,"OfxGetPlugin");printf("plugins %d\n",np());pl=gp_(0);PS hp;OfxHost ho={(OfxPropertySetHandle)&hp,fs};pl->setHost(&ho);
 int r1=act(kOfxActionLoad),r2=act(kOfxActionDescribe),r3=act(kOfxImageEffectActionDescribeInContext);printf("load %d describe %d ctx %d\n",r1,r2,r3);
 for(auto&n:E.order){auto&p=E.par[n];p.d=p.p.at(kOfxParamPropDefault,0).d;p.i=p.p.at(kOfxParamPropDefault,0).i;}printf("params %d create %d\n",(int)E.order.size(),act(kOfxActionCreateInstance));
 FILE*f=fopen("cases.bin","rb");int N;fread(&N,4,1,f);fread(&W,4,1,f);fread(&H,4,1,f);src.resize(W*H*4);dst.resize(W*H*4);vector<float>rnd(W*H*4),sc(W*H*4);fread(rnd.data(),4,rnd.size(),f);fread(sc.data(),4,sc.size(),f);src=rnd;
 show("defaults");printf("press before any frame, host refuses: ");failGet=true;printf("%d\n",press("autoBal"));
 FILE*o=fopen("out.bin","wb");const char*tw[]={"strength","exposure","warmth","tint","contrast","saturation","highlights","shadows","whites","blacks"},*ba[]={"balBlack","balRed","balGreen","balBlue","balGamma"};
 int bad=0;for(int c=0;c<N;c++){double v[29];fread(v,8,29,f);E.par["look"].i=v[0];E.par["footage"].i=v[1];E.par["convLut"].s=v[2]?"\"conv \xC3\xA9.cube\" ":"";{const char*cu[]={"cLiftR","cLiftG","cLiftB","cGammaR","cGammaG","cGammaB","cGainR","cGainG","cGainB","cCon","cSat"};for(int i=0;i<11;i++)E.par[cu[i]].d=v[18+i];}for(int i=0;i<10;i++)E.par[tw[i]].d=v[3+i];for(int i=0;i<5;i++)E.par[ba[i]].d=v[13+i];neg=c&1;bad+=rend()!=0;if(neg)for(int y=0;y<H/2;y++)for(int x=0;x<0;x++);fwrite(dst.data(),4,dst.size(),o);}fclose(o);printf("cases %d bad %d\n",N,bad);neg=false;
 E.par["convLut"].s="";E.par["footage"].i=0;E.par["look"].i=0;src=sc;failGet=false;press("resetAll");press("resetBal");press("autoBal");show("auto (direct)");press("nextLook");show("next1");press("nextLook");show("next2");press("resetBal");rend();failGet=true;press("autoBal");show("auto (fallback)");
 E.par["convLut"].s="C:\\nope.cube";press("convLut");printf("missing lut render %d\n",rend());
 src[0]=0.f/0.f*0+NAN;src[1]=INFINITY;src[2]=-5;rend();bool fin=true;for(float x:dst)fin&=isfinite(x)||0;printf("nan safe %d\n",fin);
 W=3840;H=2160;src.assign((size_t)W*H*4,.4f);dst.resize(src.size());rend();auto t=chrono::steady_clock::now();for(int i=0;i<5;i++)rend();printf("4K frame %.0f ms on 2 threads\n",chrono::duration<double,milli>(chrono::steady_clock::now()-t).count()/5);
 t=chrono::steady_clock::now();for(int i=0;i<5;i++){E.par["exposure"].d=i+1;rend();}printf("4K while dragging %.0f ms\n",chrono::duration<double,milli>(chrono::steady_clock::now()-t).count()/5);
 W=100;H=50;src=rnd;dst.assign(src.size(),0);press("loadApp");printf("loaded look %d strength %.2f warmth %.2f red %.4f cGainR %.4f footage %d\n",E.par["look"].i,E.par["strength"].d,E.par["warmth"].d,E.par["balRed"].d,E.par["cGainR"].d,E.par["footage"].i);E.par["convLut"].s="";rend();{FILE*o2=fopen("out2.bin","wb");fwrite(dst.data(),4,dst.size(),o2);fclose(o2);}
 printf("areas file %d start %.2f vignette %.1f detail %.1f\n",(int)E.par["areaFile"].s.size(),E.par["areaStart"].d,E.par["vAmount"].d,E.par["dDetail"].d);
 E.par["sExposure"].d=25;E.par["sX"].d=30;E.par["sTurn"].d=20;E.par["areaOn"].i=0;rend();{FILE*o3=fopen("out3.bin","wb");fwrite(dst.data(),4,dst.size(),o3);fclose(o3);}E.par["sExposure"].d=0;E.par["areaOn"].i=1;
 {auto want=[&](const char*t,int m){E.par["look"].i=m;press("look");printf("%s vignette %.0f detail %.0f\n",t,E.par["vAmount"].d,E.par["dDetail"].d);};for(auto&n:E.order)if(E.par[n].type==kOfxParamTypeDouble&&(n[0]=='v'||n[0]=='d'))E.par[n].d=E.par[n].p.at(kOfxParamPropDefault,0).d;want("layered look",17);want("plain look",0);printf("menu 16 is %s\n",E.par["look"].p.at(kOfxParamPropChoiceOption,16).s.c_str());}
 W=3840;H=2160;src.assign((size_t)W*H*4,.4f);for(size_t i=0;i<src.size();i+=4)src[i]=(i%977)/977.f;dst.resize(src.size());press("loadApp");rend();t=chrono::steady_clock::now();for(int i=0;i<3;i++)rend();printf("4K with loaded extras %.0f ms on 2 threads\n",chrono::duration<double,milli>(chrono::steady_clock::now()-t).count()/3);
r1=act(kOfxActionDestroyInstance);r2=act(kOfxActionUnload);printf("destroy %d unload %d leaked images %d open edits %d\n",r1,r2,live,edits);}
