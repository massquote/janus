#version 120
// Janus energy cube: ray-marched glass box with caustic veins, a bright core and
// 3D lightning. Outputs PREMULTIPLIED alpha so the desktop shows through the glow.
uniform vec2 uRes;
uniform float uTime, uInt, uBolt, uBoltT;
uniform vec3 uCol;
uniform mat3 uR;  // world -> cube space (inverse of the cube's orientation), set from Python
// Colours inside while Claude works: the swirls take several
// random colours at once; the glow and edges keep uCol. uMix 0 = the plain one-colour cube.
uniform float uMix, uHue, uSpread, uSat, uWhite;
vec3 hsv(float h,float s,float v){vec3 k=clamp(abs(fract(h+vec3(0.,2./3.,1./3.))*6.-3.)-1.,0.,1.);
  return v*mix(vec3(1.),k,s);}
float h1(float n){return fract(sin(n)*43758.5453);}
float h2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float nz(vec3 x){vec3 p=floor(x),f=fract(x);f=f*f*(3.-2.*f);float n=p.x+p.y*57.+113.*p.z;
  return mix(mix(mix(h1(n),h1(n+1.),f.x),mix(h1(n+57.),h1(n+58.),f.x),f.y),
             mix(mix(h1(n+113.),h1(n+114.),f.x),mix(h1(n+170.),h1(n+171.),f.x),f.y),f.z);}
float fbm(vec3 p){float v=0.,a=.5;for(int i=0;i<3;i++){v+=a*nz(p);p=p*2.03+1.7;a*=.5;}return v;}

float caustic(vec2 uv,float t){
  vec2 p=uv*6.2831-250.,i=p;float c=1.,k=.005;
  for(int n=0;n<4;n++){float tt=t*(1.-(3.5/float(n+1)));
    i=p+vec2(cos(tt-i.x)+sin(tt+i.y),sin(tt-i.y)+cos(tt+i.x));
    c+=1./length(vec2(p.x/(sin(i.x+tt)/k),p.y/(cos(i.y+tt)/k)));}
  c/=4.;c=1.17-pow(c,1.4);return pow(abs(c),8.);
}

float bolts(vec3 p){
  float d=0.;
  for(int i=0;i<4;i++){
    float s=floor(uBoltT)*7.13+float(i)*17.31;
    if(h1(s*1.31)>.7)continue;
    vec3 dir=normalize(vec3(h1(s),h1(s+1.),h1(s+2.))-.5+1e-3);
    float L=.55+.45*h1(s+3.);
    vec3 q=p+(vec3(nz(p*6.+s),nz(p*6.+s+5.),nz(p*6.+s+9.))-.5)*.32;
    q+=(vec3(nz(p*17.+s),nz(p*17.+s+3.),nz(p*17.+s+7.))-.5)*.08;
    float t=clamp(dot(q,dir),0.,L);
    float r=length(q-dir*t);
    d+=.0022/(r*r+.0004)*(1.-.75*t/L)*(.6+.4*h1(s+4.));
  }
  return d;
}

void main(){
  vec2 uv=(gl_FragCoord.xy-.5*uRes)/uRes.y;
  vec3 ro=vec3(0.,0.,8.),rd=normalize(vec3(uv,-1.75));
  ro=uR*ro;rd=uR*rd;
  vec3 rdS=rd+1e-5;

  float tc=max(-dot(ro,rd),0.),dc=length(ro+rd*tc);
  float fade=smoothstep(.5,.3,length(uv));            // halo reaches 0 before the window edge
  vec3 col=uCol*uInt*.6*exp(-max(dc-.9,0.)*2.8)*fade;
  float body=0.;

  vec3 m=1./rdS,n=m*ro,k=abs(m),t1=-n-k,t2=-n+k;
  float tN=max(max(t1.x,t1.y),t1.z),tF=min(min(t2.x,t2.y),t2.z);
  if(tN<tF&&tF>0.){
    vec3 pe=ro+rd*tN,ap=abs(pe),a=1.-ap;
    float e1=min(min(a.x,a.y),a.z),e3=max(max(a.x,a.y),a.z),e2=a.x+a.y+a.z-e1-e3;
    vec3 nr=sign(pe)*step(ap.yzx,ap)*step(ap.zxy,ap);
    float fres=pow(1.-abs(dot(nr,rd)),3.);

    const int STEPS=30;
    float dt=(tF-tN)/float(STEPS),T=1.,tm=uTime;
    vec3 acc=vec3(0.);
    float j=h2(gl_FragCoord.xy+fract(tm));
    for(int i=0;i<STEPS;i++){
      vec3 p=ro+rd*(tN+(float(i)+j)*dt);
      float r=length(p);
      vec3 w=p*1.25+vec3(0.,tm*.12,tm*.05);
      float f=fbm(w+fbm(w*1.4-tm*.08)*1.3);
      float c=caustic(p.xy*.32+.5+p.z*.18+f*.25,tm*.55)+caustic(p.zx*.32+.5-p.y*.18+f*.25,tm*.47);
      float dens=(c*1.5+pow(f,4.)*.9)*uInt;
      float core=.07/(r*r+.02)*uInt;
      vec3 pc=mix(uCol,hsv(uHue+(f+dot(p,vec3(.21,.33,.27))*.6)*uSpread,uSat,1.),uMix);
      vec3 hot=mix(uCol,vec3(1.),.75);
      vec3 em=mix(pc*1.2,mix(pc,vec3(1.),mix(.75,uWhite,uMix)),clamp(c*.7,0.,1.))*dens+hot*core;
      if(uBolt>.01)em+=mix(uCol,vec3(1.),.85)*bolts(p)*uBolt;
      acc+=em*T*dt;
      T*=exp(-dens*dt*.18);
    }
    col+=acc*1.15;
    col+=mix(uCol,vec3(1.),.55)*exp(-e2*40.)*(.35+.55*uInt);
    col+=vec3(.75,.88,1.)*fres*.22;
    col+=uCol*.04;
    body=.55;                                          // dark glass, so the cube reads as solid
  }
  col=1.-exp(-col*1.5);
  float alpha=max(clamp(max(max(col.r,col.g),col.b)*1.2,0.,1.),body);
  gl_FragColor=vec4(min(col,vec3(alpha)),alpha);
}
