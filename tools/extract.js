// Reads literal data out of a script WITHOUT running it.
const fs=require('fs'),acorn=require('acorn');
const [,,src,out]=process.argv;
const ast=acorn.parse(fs.readFileSync(src,'utf8'),{ecmaVersion:'latest',sourceType:'module'});
const env=new Map(),BAD=Symbol('bad');
function ev(n){ if(!n) return null;
 switch(n.type){
 case 'Literal': return n.regex||n.bigint?BAD:n.value;
 case 'TemplateLiteral': return n.expressions.length?BAD:n.quasis[0].value.cooked;
 case 'UnaryExpression':{const a=ev(n.argument); if(a===BAD)return BAD; if(n.operator==='!')return !a; if(n.operator==='-')return -a; if(n.operator==='void')return null; return BAD;}
 case 'Identifier': return env.has(n.name)?env.get(n.name):BAD;
 case 'ArrayExpression':{const r=[];for(const e of n.elements){ if(e&&e.type==='SpreadElement'){const v=ev(e.argument);if(!Array.isArray(v))return BAD;r.push(...v);continue;} const v=ev(e);if(v===BAD)return BAD;r.push(v);}return r;}
 case 'ObjectExpression':{const r={};for(const p of n.properties){ if(p.type!=='Property'){const v=ev(p.argument);if(v===BAD||typeof v!=='object')return BAD;Object.assign(r,v);continue;} if(p.computed)return BAD; const v=ev(p.value);if(v===BAD)return BAD;r[p.key.name??p.key.value]=v;}return r;}
 case 'CallExpression': if(n.callee.type==='MemberExpression'&&n.callee.object.name==='JSON'&&n.callee.property.name==='parse'&&n.arguments.length===1){const v=ev(n.arguments[0]);try{return typeof v==='string'?JSON.parse(v):BAD}catch{return BAD}} return BAD;
 default: return BAD;}}
const res={};
for(const s of ast.body){ const d=s.type==='VariableDeclaration'?s:(s.type==='ExportNamedDeclaration'&&s.declaration?.type==='VariableDeclaration'?s.declaration:null); if(!d)continue;
 for(const v of d.declarations){ if(v.id.type!=='Identifier'||!v.init)continue; const x=ev(v.init); if(x===BAD)continue; env.set(v.id.name,x); const size=v.end-v.start; if(x&&typeof x==='object'&&size>1500)res[v.id.name]=x; }}
fs.writeFileSync(out,JSON.stringify(res));
for(const [k,x] of Object.entries(res).sort((a,b)=>JSON.stringify(b[1]).length-JSON.stringify(a[1]).length).slice(0,45)){const a=Array.isArray(x);const f=a?x[0]:x;console.log(k,(JSON.stringify(x).length/1e3|0)+'k',a?'['+x.length+']':'{}',f&&typeof f==='object'?Object.keys(f).slice(0,28).join(','):String(f).slice(0,60));}
