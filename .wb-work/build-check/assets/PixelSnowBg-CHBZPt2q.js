import{E as e,F as t,H as n,O as r,T as i,_ as a,c as o,d as s,h as c,s as l,ut as u}from"./runtime-core.esm-bundler-DQhaFq9I.js";import{t as d}from"./_plugin-vue_export-helper-BDNMzG2s.js";var f=9,p=5,m=8,h=4e3,g=1.4,_=`#version 300 es
in vec2 aPosition;
void main() {
  gl_Position = vec4(aPosition, 0.0, 1.0);
}`,ee=`#version 300 es
precision highp float;
precision highp int;
uniform sampler2D uAtlas;
flat in ivec2 vOrigin;
flat in ivec2 vCell;
flat in int vSize;
flat in float vLight;
out vec4 outColor;
void main() {
  ivec2 local = ivec2(gl_FragCoord.xy) - vOrigin;
  if (local.x < 0 || local.y < 0 || local.x >= vSize || local.y >= vSize) discard;
  vec4 texel = texelFetch(uAtlas, vCell + local, 0);
  if (texel.r < 0.5) discard;
  outColor = vec4(vLight, texel.g * vLight, 0.0, 1.0);
}`,te=`#version 300 es
precision highp float;
precision highp int;
uniform sampler2D uPile;
uniform float uTime;
uniform float uLight;
out vec4 outColor;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

void main() {
  ivec2 cell = ivec2(gl_FragCoord.xy);
  float height = texelFetch(uPile, ivec2(cell.x, 0), 0).r;
  float row = float(cell.y);
  if (row >= floor(height + 0.5)) discard;
  float below = floor(height + 0.5) - row;
  float crest = below <= 1.0 ? 1.0 : 0.0;
  ivec2 bayerCell = cell & 3;
  int bayerIndex = bayerCell.x + bayerCell.y * 4;
  float bayer[16] = float[16](0.0, 8.0, 2.0, 10.0, 12.0, 4.0, 14.0, 6.0, 3.0, 11.0, 1.0, 9.0, 15.0, 7.0, 13.0, 5.0);
  float threshold = (bayer[bayerIndex] + 0.5) / 16.0;
  float shade = clamp((below - 1.0) / 9.0, 0.0, 1.0) * 3.0;
  float step3 = floor(shade) + step(threshold, fract(shade));
  float body = 0.94 - step3 * 0.13;
  float glint = below <= 3.0 ? step(0.992, hash(vec2(cell) + floor(uTime * 1.1 + hash(vec2(cell.yx)) * 9.0))) : 0.0;
  float core = crest * 0.6 + glint;
  outColor = vec4(body, core, 0.0, 1.0) * uLight;
}`,ne=`#version 300 es
precision highp float;
uniform sampler2D uSource;
uniform vec2 uTexel;
uniform vec2 uTarget;
out vec4 outColor;
void main() {
  vec2 uv = gl_FragCoord.xy / uTarget;
  vec4 sum = texture(uSource, uv) * 4.0;
  sum += texture(uSource, uv - uTexel);
  sum += texture(uSource, uv + uTexel);
  sum += texture(uSource, uv + vec2(uTexel.x, -uTexel.y));
  sum += texture(uSource, uv - vec2(uTexel.x, -uTexel.y));
  outColor = sum / 8.0;
}`,re=`#version 300 es
precision highp float;
uniform sampler2D uSource;
uniform sampler2D uBase;
uniform vec2 uTexel;
uniform vec2 uTarget;
out vec4 outColor;
void main() {
  vec2 uv = gl_FragCoord.xy / uTarget;
  vec2 h = uTexel * 0.5;
  vec4 sum = texture(uSource, uv + vec2(-h.x * 2.0, 0.0));
  sum += texture(uSource, uv + vec2(h.x * 2.0, 0.0));
  sum += texture(uSource, uv + vec2(0.0, -h.y * 2.0));
  sum += texture(uSource, uv + vec2(0.0, h.y * 2.0));
  sum += texture(uSource, uv + vec2(-h.x, h.y)) * 2.0;
  sum += texture(uSource, uv + h) * 2.0;
  sum += texture(uSource, uv + vec2(h.x, -h.y)) * 2.0;
  sum += texture(uSource, uv - h) * 2.0;
  outColor = (sum / 12.0 + texture(uBase, uv)) * 0.5;
}`,ie=`#version 300 es
precision highp float;
uniform sampler2D uSnow;
uniform sampler2D uGlowMap;
uniform vec2 uResolution;
uniform vec2 uGrid;
uniform float uPixel;
uniform vec3 uColor;
uniform float uBrightness;
uniform float uGlow;
uniform float uFade;
uniform float uOpacity;
uniform float uLightMode;
out vec4 outColor;

float smootherstep(float edge, float x) {
  float t = clamp(x / max(edge, 0.0001), 0.0, 1.0);
  return t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
}

void main() {
  vec2 uv = gl_FragCoord.xy / uResolution;
  ivec2 cell = ivec2(floor(gl_FragCoord.xy / uPixel));
  vec4 snow = texelFetch(uSnow, clamp(cell, ivec2(0), ivec2(uGrid) - 1), 0);
  vec2 glow = texture(uGlowMap, gl_FragCoord.xy / (uGrid * uPixel)).rg;
  float edge = uFade * 0.5;
  float mask = smootherstep(edge, uv.x) * smootherstep(edge, 1.0 - uv.x) * smootherstep(edge, uv.y) * smootherstep(edge, 1.0 - uv.y);
  mask *= uOpacity;
  float body = clamp(snow.r * uBrightness, 0.0, 1.0);
  float core = clamp(snow.g * uBrightness, 0.0, 1.0);
  float halo = clamp(glow.r * uGlow * uBrightness, 0.0, 1.0);
  if (uLightMode > 0.5) {
    vec3 tint = mix(uColor, vec3(1.0), clamp(core / max(body, 0.001), 0.0, 1.0) * 0.45);
    float alpha = body * 0.95;
    vec4 color = vec4(tint * alpha, alpha);
    float soft = halo * 0.22 * (1.0 - alpha);
    color += vec4(uColor * soft, soft);
    outColor = color * mask;
  } else {
    vec3 color = uColor * (body * 0.82 + core * 0.18) + uColor * halo * 0.55;
    color = 1.0 - exp(-color * 1.6);
    color *= mask;
    outColor = vec4(color, max(color.r, max(color.g, color.b)));
  }
}`,ae=a({__name:`PixelSnow`,props:{color:{default:`#ffffff`},variant:{default:`snowflake`},density:{default:.5},speed:{default:1},wind:{default:.25},sway:{default:.5},flakeSize:{default:1},pixelSize:{default:3},depth:{default:.6},brightness:{default:1},glow:{default:.8},twinkle:{default:.35},accumulate:{type:Boolean,default:!1},mouseInteraction:{type:Boolean,default:!0},intro:{type:Boolean,default:!0},fade:{default:0},opacity:{default:1},lightMode:{type:Boolean,default:!1},paused:{type:Boolean,default:!1},dpr:{default:void 0},className:{default:``}},setup(a){let c={square:[[`@`],[`oo`,`oo`],[`xox`,`o@o`,`xox`],[`xoox`,`o@@o`,`o@@o`,`xoox`],[`xooox`,`oo@oo`,`o@@@o`,`oo@oo`,`xooox`],[`xox`,`o@o`,`xox`],[`xoox`,`o@@o`,`o@@o`,`xoox`],[`xooox`,`oo@oo`,`o@@@o`,`oo@oo`,`xooox`]],round:[[`@`],[`.x.`,`x@x`,`.x.`],[`.xx.`,`x@@x`,`x@@x`,`.xx.`],[`.xxx.`,`xo@ox`,`x@@@x`,`xo@ox`,`.xxx.`],[`..xxx..`,`.xooox.`,`xoo@oox`,`xo@@@ox`,`xoo@oox`,`.xooox.`,`..xxx..`],[`.xx.`,`x@@x`,`x@@x`,`.xx.`],[`.xxx.`,`xo@ox`,`x@@@x`,`xo@ox`,`.xxx.`],[`..xxx..`,`.xooox.`,`xoo@oox`,`xo@@@ox`,`xoo@oox`,`.xooox.`,`..xxx..`]],snowflake:[[`@`],[`.x.`,`x@x`,`.x.`],[`..x..`,`x.o.x`,`.o@o.`,`x.o.x`,`..x..`],[`...x...`,`.x.o.x.`,`..ooo..`,`xoo@oox`,`..ooo..`,`.x.o.x.`,`...x...`],[`....x....`,`.x..o..x.`,`..o.o.o..`,`...ooo...`,`xooo@ooox`,`...ooo...`,`..o.o.o..`,`.x..o..x.`,`....x....`],[`x...x`,`.o.o.`,`..@..`,`.o.o.`,`x...x`],[`x..x..x`,`.o.o.o.`,`..ooo..`,`xoo@oox`,`..ooo..`,`.o.o.o.`,`x..x..x`],[`x...x...x`,`.o..o..o.`,`..o.o.o..`,`...ooo...`,`xooo@ooox`,`...ooo...`,`..o.o.o..`,`.o..o..o.`,`x...x...x`]]},d=[`square`,`round`,`snowflake`],ae=[.46,.27,.15,.08,.04],v=[16,24,34,48,66],oe=[.42,.58,.76,.92,1],se=`#version 300 es
in vec2 aCorner;
in vec4 aFlake;
uniform vec2 uGrid;
uniform vec4 uSizes;
uniform float uLargest;
flat out ivec2 vOrigin;
flat out ivec2 vCell;
flat out int vSize;
flat out float vLight;
void main() {
  int index = int(aFlake.z + 0.5);
  int slot = index % ${m};
  int variant = index / ${m};
  int level = slot < ${p} ? slot : slot - 3;
  float size = level == 0 ? 1.0 : (level == 1 ? uSizes.x : (level == 2 ? uSizes.y : (level == 3 ? uSizes.z : uLargest)));
  vec2 origin = floor(aFlake.xy) - floor(size * 0.5);
  origin.y = uGrid.y - origin.y - size;
  vec2 corner = origin + (aCorner * 0.5 + 0.5) * size;
  gl_Position = vec4(corner / uGrid * 2.0 - 1.0, 0.0, 1.0);
  vOrigin = ivec2(origin);
  vCell = ivec2(slot * ${f}, variant * ${f});
  vSize = int(size);
  vLight = aFlake.w;
}`,y=(e,t,n)=>Math.min(n,Math.max(t,e)),ce=e=>{let t=e>>>0;return()=>{t=t+1831565813>>>0;let e=t;return e=Math.imul(e^e>>>15,e|1),e^=e+Math.imul(e^e>>>7,e|61),((e^e>>>14)>>>0)/4294967296}},b=(e,t,n)=>{let r=e.createShader(t);return r?(e.shaderSource(r,n),e.compileShader(r),e.getShaderParameter(r,e.COMPILE_STATUS)?r:(e.deleteShader(r),null)):null},x=(e,t,n,r)=>{let i=b(e,e.VERTEX_SHADER,t),a=b(e,e.FRAGMENT_SHADER,n),o=e.createProgram();if(!i||!a||!o)return null;if(e.attachShader(o,i),e.attachShader(o,a),r.forEach((t,n)=>e.bindAttribLocation(o,n,t)),e.linkProgram(o),e.deleteShader(i),e.deleteShader(a),!e.getProgramParameter(o,e.LINK_STATUS))return e.deleteProgram(o),null;let s={},c=e.getProgramParameter(o,e.ACTIVE_UNIFORMS);for(let t=0;t<c;t++){let n=e.getActiveUniform(o,t);n&&(s[n.name]=e.getUniformLocation(o,n.name))}return{program:o,uniforms:s}},le=()=>{let e=f*d.length,t=new Uint8Array(72*e*4);return d.forEach((e,n)=>{c[e].forEach((e,r)=>{e.forEach((e,i)=>{for(let a=0;a<e.length;a++){let o=e[a];if(o===`.`)continue;let s=((n*f+i)*72+r*f+a)*4;t[s]=255,t[s+1]=o===`@`?255:o===`o`?128:0,t[s+3]=255}})})}),{data:t,width:72,height:e}},S=a,ue=n(null),C=n(null),w=null,T=null,E=l(()=>({color:String(S.color),variant:Math.max(0,d.indexOf(S.variant)),density:y(S.density,0,1),speed:S.speed,wind:y(S.wind,-2,2),sway:Math.max(0,S.sway),flakeSize:y(S.flakeSize,0,2),pixelSize:Math.round(y(S.pixelSize,1,12)),depth:y(S.depth,0,1),brightness:Math.max(0,S.brightness),glow:Math.max(0,S.glow),twinkle:y(S.twinkle,0,1),accumulate:S.accumulate,mouseInteraction:S.mouseInteraction,intro:S.intro,fade:y(S.fade,0,1),opacity:y(S.opacity,0,1),lightMode:S.lightMode,paused:S.paused,dpr:S.dpr}));return t(E,()=>{w?.()}),i(()=>{let e=ue.value,t=C.value,n=t?.getContext(`webgl2`,{alpha:!0,premultipliedAlpha:!0,antialias:!1,depth:!1,stencil:!1});if(!e||!t||!n)return;let r={flake:x(n,se,ee,[`aCorner`,`aFlake`]),pile:x(n,_,te,[`aPosition`]),down:x(n,_,ne,[`aPosition`]),up:x(n,_,re,[`aPosition`]),composite:x(n,_,ie,[`aPosition`])};if(Object.values(r).some(e=>!e))return;let i=le(),a=n.createTexture();n.bindTexture(n.TEXTURE_2D,a),n.texImage2D(n.TEXTURE_2D,0,n.RGBA,i.width,i.height,0,n.RGBA,n.UNSIGNED_BYTE,i.data),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MIN_FILTER,n.NEAREST),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MAG_FILTER,n.NEAREST);let o=n.createBuffer(),s=n.createVertexArray();n.bindVertexArray(s),n.bindBuffer(n.ARRAY_BUFFER,o),n.bufferData(n.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),n.STATIC_DRAW),n.enableVertexAttribArray(0),n.vertexAttribPointer(0,2,n.FLOAT,!1,0,0);let l=n.createBuffer(),u=n.createBuffer(),f=n.createVertexArray();n.bindVertexArray(f),n.bindBuffer(n.ARRAY_BUFFER,l),n.bufferData(n.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),n.STATIC_DRAW),n.enableVertexAttribArray(0),n.vertexAttribPointer(0,2,n.FLOAT,!1,0,0),n.bindBuffer(n.ARRAY_BUFFER,u),n.enableVertexAttribArray(1),n.vertexAttribPointer(1,4,n.FLOAT,!1,0,0),n.vertexAttribDivisor(1,1),n.bindVertexArray(null);let b=e=>{let t={texture:n.createTexture(),framebuffer:n.createFramebuffer(),width:0,height:0};return n.bindTexture(n.TEXTURE_2D,t.texture),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MIN_FILTER,e),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MAG_FILTER,e),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_WRAP_S,n.CLAMP_TO_EDGE),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_WRAP_T,n.CLAMP_TO_EDGE),t},S=(e,t,r)=>{(e.width!==t||e.height!==r)&&(e.width=t,e.height=r,n.bindTexture(n.TEXTURE_2D,e.texture),n.texImage2D(n.TEXTURE_2D,0,n.RGBA,t,r,0,n.RGBA,n.UNSIGNED_BYTE,null),n.bindFramebuffer(n.FRAMEBUFFER,e.framebuffer),n.framebufferTexture2D(n.FRAMEBUFFER,n.COLOR_ATTACHMENT0,n.TEXTURE_2D,e.texture,0))},D=b(n.NEAREST),O=n.createTexture();n.bindTexture(n.TEXTURE_2D,O),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MIN_FILTER,n.NEAREST),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_MAG_FILTER,n.NEAREST),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_WRAP_S,n.CLAMP_TO_EDGE),n.texParameteri(n.TEXTURE_2D,n.TEXTURE_WRAP_T,n.CLAMP_TO_EDGE);let k=new Float32Array,A=0,j=[b(n.LINEAR),b(n.LINEAR),b(n.LINEAR)],M=[b(n.LINEAR),b(n.LINEAR)],N=document.createElement(`canvas`).getContext(`2d`,{willReadFrequently:!0}),P=window.matchMedia?.(`(prefers-reduced-motion: reduce)`).matches??!1,F=new Map,de=e=>{let t=F.get(e);if(t)return t;let n=[1,1,1];if(N){N.clearRect(0,0,1,1),N.fillStyle=`#ffffff`,N.fillStyle=e,N.fillRect(0,0,1,1);let[t,r,i]=N.getImageData(0,0,1,1).data;n=[t/255,r/255,i/255]}return F.set(e,n),n},I=ce(4271),L=[],R={width:1,height:1,ratio:1,pixel:1,gridWidth:1,gridHeight:1},z={x:0,y:0,vx:0,vy:0,inside:!1,time:0},B={time:0,intro:E.value.intro&&!P?0:1,push:0},V=new Float32Array(h*4),H=0,U=0,W=!0,G=(e,t)=>{let n=t.flakeSize-1,r=0,i=ae.map((e,t)=>e*2.2**(n*(t-1.5))),a=i.reduce((e,t)=>e+t,0);for(let t=0;t<p;t++)if(r+=i[t]/a,e<=r)return t;return 4},K=(e,t,n)=>{e.level=G(I(),t),e.x=I()*(R.width+40)-20,e.y=n?-10-I()*30:I()*R.height,e.vx=0,e.vy=v[e.level],e.phase=I()*Math.PI*2,e.rate=.6+I()*.9,e.sparkle=I()*100,e.drift=.7+I()*.6,e.alt=I()<.5,e.reveal=I(),e.levelSize=t.flakeSize},q=e=>{let t=Math.round(y(R.width*R.height*e.density/1100,0,h));for(;L.length<t;){let t={};K(t,e,!1),L.push(t)}L.length>t&&(L.length=t)},fe=(e,t)=>{let n=e.speed,r=e.wind*46,i=B.push>.001&&z.inside,a=e.accumulate&&n>0&&k.length>0;for(let o of L){o.levelSize!==e.flakeSize&&(o.level=G(I(),e),o.levelSize=e.flakeSize);let s=o.level,c=1-e.depth*(1-(s+1)/p)*.75,l=Math.sin(B.time*o.rate+o.phase)*e.sway*(6+s*7),u=(r*c+l)*o.drift,d=v[s]*c*n*o.drift,f=1-Math.exp(-t*2.2);if(o.vx+=(u-o.vx)*f,o.vy+=(d-o.vy)*f,i){let e=o.x-z.x,n=o.y-z.y,r=Math.hypot(e,n);if(r<120&&r>.001){let i=1-r/120,a=i*i*i*B.push*1500*t,s=i*i*B.push*t*5;o.vx+=e/r*a+z.vx*s,o.vy+=n/r*a+z.vy*s}}if(o.x+=o.vx*t,o.y+=o.vy*t,a){let t=Math.floor(o.x/R.pixel);if(t>=0&&t<k.length){let n=R.height-k[t]*R.pixel;if(o.y>=n&&k[t]>.5){let n=s;for(let e=-n;e<=n;e++){let r=t+e;r>=0&&r<k.length&&(k[r]+=(.35+s*.15)*(1-Math.abs(e)/(n+1)))}K(o,e,!0),o.reveal=-1;continue}}}(n>=0?o.y>R.height+24:o.y<-24)&&(K(o,e,!0),o.reveal=-1,n<0&&(o.y=R.height+10+I()*30)),o.x<-24?o.x+=R.width+48:o.x>R.width+24&&(o.x-=R.width+48)}},pe=(e,t)=>{if(!k.length)return;let n=Math.max(4,R.gridHeight*.08);if(e.accumulate&&e.speed>0){let r=(.25+e.density*.9)*t*Math.min(1,e.speed);for(let e=0;e<k.length;e++){let t=.55+.45*Math.sin(e*.045+Math.sin(e*.013)*2.1)*Math.sin(e*.021+1.3);k[e]<n*t&&(k[e]+=r*(.6+.8*t))}}for(let e=0;e<2;e++){let t=e===0;for(let e=0;e<k.length-1;e++){let n=t?e:k.length-2-e,r=k[n]-k[n+1];if(Math.abs(r)>1.2){let e=(Math.abs(r)-1.2)*.5*Math.sign(r);k[n]-=e,k[n+1]+=e}}}for(let r=0;r<k.length;r++){let i=Math.max(0,k[r]-n),a=e.accumulate&&e.speed>0?i*.8:2+k[r]*.6;k[r]=Math.max(0,k[r]-a*t)}},J=(e,t,r,i)=>{n.bindFramebuffer(n.FRAMEBUFFER,t?t.framebuffer:null),n.viewport(0,0,r,i),n.useProgram(e.program),n.drawArrays(n.TRIANGLES,0,3)},Y=(e,t,r,i)=>{n.activeTexture(n.TEXTURE0+r),n.bindTexture(n.TEXTURE_2D,i),n.uniform1i(e.uniforms[t],r)},X=()=>{let e=E.value;S(D,R.gridWidth,R.gridHeight);let i=0,o=c[d[e.variant]].map(e=>e.length),l=B.intro*1.75;for(let t of L){let n=t.level,r=1-e.depth*(1-oe[n]),a=Math.max(0,Math.sin(B.time*.9+t.sparkle))**60*e.twinkle,o=t.reveal<0||B.intro>=1?1:y((l-t.y/R.height-t.reveal*.25)/.35,0,1);if(o<=0)continue;let s=n>=2&&t.alt?n+3:n,c=i*4;V[c]=t.x/R.pixel,V[c+1]=t.y/R.pixel,V[c+2]=e.variant*m+s,V[c+3]=Math.min(1,r*(.85+a*.6))*o*o,i++}if(n.bindFramebuffer(n.FRAMEBUFFER,D.framebuffer),n.viewport(0,0,D.width,D.height),n.clearColor(0,0,0,0),n.clear(n.COLOR_BUFFER_BIT),k.length&&k.some(e=>e>.4)){n.bindTexture(n.TEXTURE_2D,O),A===k.length?n.texSubImage2D(n.TEXTURE_2D,0,0,0,A,1,n.RED,n.FLOAT,k):(A=k.length,n.texImage2D(n.TEXTURE_2D,0,n.R32F,A,1,0,n.RED,n.FLOAT,k));let t=r.pile;n.useProgram(t.program),n.activeTexture(n.TEXTURE0),n.bindTexture(n.TEXTURE_2D,O),n.uniform1i(t.uniforms.uPile,0),n.uniform1f(t.uniforms.uTime,B.time),n.uniform1f(t.uniforms.uLight,1-e.depth*.1),n.bindVertexArray(s),n.drawArrays(n.TRIANGLES,0,3)}if(i>0){let e=r.flake;n.useProgram(e.program),n.uniform2f(e.uniforms.uGrid,D.width,D.height),n.uniform4f(e.uniforms.uSizes,o[1],o[2],o[3],0),n.uniform1f(e.uniforms.uLargest,o[4]),n.activeTexture(n.TEXTURE0),n.bindTexture(n.TEXTURE_2D,a),n.uniform1i(e.uniforms.uAtlas,0),n.enable(n.BLEND),n.blendEquation(n.MAX),n.bindVertexArray(f),n.bindBuffer(n.ARRAY_BUFFER,u),n.bufferData(n.ARRAY_BUFFER,V.subarray(0,i*4),n.DYNAMIC_DRAW),n.drawArraysInstanced(n.TRIANGLE_STRIP,0,4,i),n.blendEquation(n.FUNC_ADD),n.disable(n.BLEND)}n.bindVertexArray(s);let p=D;for(let e=0;e<j.length;e++){let t=j[e];S(t,Math.max(1,Math.ceil(p.width/2)),Math.max(1,Math.ceil(p.height/2))),n.useProgram(r.down.program),n.uniform2f(r.down.uniforms.uTexel,1/p.width,1/p.height),n.uniform2f(r.down.uniforms.uTarget,t.width,t.height),Y(r.down,`uSource`,0,p.texture),J(r.down,t,t.width,t.height),p=t}for(let e=M.length-1;e>=0;e--){let t=e===M.length-1?j[j.length-1]:M[e+1],i=M[e];S(i,j[e].width,j[e].height),n.useProgram(r.up.program),n.uniform2f(r.up.uniforms.uTexel,1/t.width,1/t.height),n.uniform2f(r.up.uniforms.uTarget,i.width,i.height),Y(r.up,`uSource`,0,t.texture),Y(r.up,`uBase`,1,j[e].texture),J(r.up,i,i.width,i.height)}let h=r.composite,g=h.uniforms;n.useProgram(h.program),n.uniform2f(g.uResolution,t.width,t.height),n.uniform2f(g.uGrid,D.width,D.height),n.uniform1f(g.uPixel,R.pixel*R.ratio),n.uniform3fv(g.uColor,de(e.color)),n.uniform1f(g.uBrightness,e.brightness),n.uniform1f(g.uGlow,e.glow),n.uniform1f(g.uFade,e.fade),n.uniform1f(g.uOpacity,e.opacity),n.uniform1f(g.uLightMode,+!!e.lightMode),Y(h,`uSnow`,0,D.texture),Y(h,`uGlowMap`,1,M[0].texture),J(h,null,t.width,t.height)},me=e=>{if(H=0,!W||document.hidden)return;let t=E.value,n=U?Math.min(.05,(e-U)/1e3):1/60;U=e;let r=!t.paused&&!P;!t.intro||P?B.intro=1:B.intro<1&&(B.intro=Math.min(1,B.intro+n/g));let i=t.mouseInteraction&&z.inside&&!P?1:0;B.push+=(i-B.push)*(1-Math.exp(-n*(i?6:3))),z.vx*=Math.exp(-n*6),z.vy*=Math.exp(-n*6),q(t),r&&(B.time+=n,fe(t,n),pe(t,n)),X(),r||Math.abs(i-B.push)>.001?H=requestAnimationFrame(me):U=0},Z=()=>{!H&&W&&!document.hidden&&(H=requestAnimationFrame(me))},Q=()=>{let n=E.value,r=Math.max(1,e.clientWidth),i=Math.max(1,e.clientHeight),a=Math.min(n.dpr||window.devicePixelRatio||1,2);R.width=r,R.height=i,R.ratio=a,R.pixel=Math.max(1,Math.round(n.pixelSize*a))/a,t.width=Math.max(1,Math.round(r*a)),t.height=Math.max(1,Math.round(i*a)),R.gridWidth=Math.max(1,Math.ceil(r/R.pixel)),R.gridHeight=Math.max(1,Math.ceil(i/R.pixel)),k.length!==R.gridWidth&&(k=new Float32Array(R.gridWidth)),q(n),X(),Z()},he=t=>{let n=e.getBoundingClientRect(),r=t.clientX-n.left,i=t.clientY-n.top,a=performance.now();if(z.inside&&z.time){let e=Math.max(1,a-z.time)/1e3;z.vx=y((r-z.x)/e,-3e3,3e3),z.vy=y((i-z.y)/e,-3e3,3e3)}z.x=r,z.y=i,z.time=a,z.inside=r>=0&&i>=0&&r<=n.width&&i<=n.height,Z()},ge=()=>{z.inside=!1,Z()},$=()=>{U=0,Z()},_e=new ResizeObserver(Q);_e.observe(e);let ve=new IntersectionObserver(e=>{W=e.some(e=>e.isIntersecting),W&&(U=0,Z())});ve.observe(e),window.addEventListener(`pointermove`,he,{passive:!0}),document.documentElement.addEventListener(`pointerleave`,ge),document.addEventListener(`visibilitychange`,$),Q();let ye=E.value.pixelSize,be=E.value.dpr;w=()=>{let e=E.value;e.pixelSize!==ye||e.dpr!==be?(ye=e.pixelSize,be=e.dpr,Q()):(q(e),H||X(),Z())},T=()=>{cancelAnimationFrame(H),w=null,_e.disconnect(),ve.disconnect(),window.removeEventListener(`pointermove`,he),document.documentElement.removeEventListener(`pointerleave`,ge),document.removeEventListener(`visibilitychange`,$);for(let e of[D,...j,...M])n.deleteTexture(e.texture),n.deleteFramebuffer(e.framebuffer);for(let e of Object.values(r))n.deleteProgram(e.program);n.deleteTexture(a),n.deleteTexture(O),n.deleteBuffer(o),n.deleteBuffer(l),n.deleteBuffer(u),n.deleteVertexArray(s),n.deleteVertexArray(f),t.isConnected||n.getExtension(`WEBGL_lose_context`)?.loseContext()}}),e(()=>{T?.(),T=null}),(e,t)=>(r(),s(`div`,{ref_key:`containerRef`,ref:ue,class:u([`pixel-snow-container`,a.className].filter(Boolean).join(` `))},[o(`canvas`,{ref_key:`canvasRef`,ref:C,class:`pixel-snow-canvas`,"aria-hidden":`true`},null,512)],2))}}),v={class:`pixel-snow-bg`,"aria-hidden":`true`},oe=d({__name:`PixelSnowBg`,props:{reduced:{type:Boolean,default:!1}},setup(e){let t=e,n=l(()=>t.reduced);return(e,t)=>(r(),s(`div`,v,[c(ae,{paused:n.value,class:`pixel-snow-bg__layer`},null,8,[`paused`])]))}},[[`__scopeId`,`data-v-02e42630`]]);export{oe as default};