import{Server}from"@modelcontextprotocol/sdk/server/index.js";import{z}from"zod";import{convert,listFormats,detectFormat}from"./tools/converter.js";
const s=new Server({name:"file-converter-mcp",version:"1.0.0"},{capabilities:{tools:{}}});
s.setRequestHandler("tools/list",async()=>({tools:[
{name:"convert",description:"Convert content between formats",inputSchema:{type:"object",properties:{input:{type:"string"},from:{type:"string"},to:{type:"string"}},required:["input","from","to"]}},
{name:"detect",description:"Detect format of input",inputSchema:{type:"object",properties:{input:{type:"string"}},required:["input"]}},
{name:"list_formats",description:"List supported formats",inputSchema:{type:"object",properties:{}}},
]}));
s.setRequestHandler("tools/call",async(req)=>{const{name:n,arguments:a}=req.params;
if(n==="convert"){const{p}=z.object({input:z.string(),from:z.string(),to:z.string()}).parse(a);return{content:[{type:"text",text:await convert(p.input,p.from,p.to)}]}}
if(n==="detect"){const{p}=z.object({input:z.string()}).parse(a);return{content:[{type:"text",text:detectFormat(p.input)}]}}
if(n==="list_formats")return{content:[{type:"text",text:JSON.stringify(listFormats())}]};
throw Error("Unknown tool")});export{server};