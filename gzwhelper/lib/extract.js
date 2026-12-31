// Reads literal data out of a script WITHOUT running it. Needs acorn.js loaded first.
function extract(src){
const ast=acorn.parse(src,{ecmaVersion:'latest',sourceType:'module'});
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
return JSON.stringify(res);
}
