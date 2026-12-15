import React,{useLayoutEffect,useRef,useState} from 'react';
import {AbsoluteFill,Composition,registerRoot,useCurrentFrame,delayRender,continueRender,cancelRender} from 'remotion';
import {createStudio} from './studio';
import {Screen} from './screen';
import {bounds,captions,sceneAt,speechAt} from './timing';
const W=1080,H=1920,FPS=30;
function Film(){
 const frame=useCurrentFrame(),t=frame/FPS,i=sceneAt(t),a=t-bounds[i],ref=useRef(null),engine=useRef(null);
 const [handle]=useState(()=>delayRender('initialize original 3D studio'));
 const done=useRef(false);
 useLayoutEffect(()=>{try{if(!engine.current)engine.current=createStudio(ref.current);engine.current.render(t);if(!done.current){done.current=true;continueRender(handle)}}catch(e){cancelRender(e)}},[t,handle]);
 useLayoutEffect(()=>()=>{if(engine.current){engine.current.dispose();engine.current=null}},[]);
 const cap=captions.find(c=>t>=c[0]&&t<c[1]),comic=i===4&&a>=8.35&&a<11.0;
 const pan=comic?{transform:'translate(-1035px, -2070px) scale(2.5)',transformOrigin:'0 0'}:{transform:'scale(1)',transformOrigin:'center'};
 return <AbsoluteFill style={{background:'#1d2337',overflow:'hidden',fontFamily:'Arial,Helvetica,sans-serif'}}>
 <AbsoluteFill style={pan}>
 <canvas ref={ref} width={W} height={H} style={{width:W,height:H,display:'block'}}/>
 <div style={{position:'absolute',left:32,top:278,width:1016,height:662,overflow:'hidden',borderRadius:3}}><Screen t={t}/></div>
 </AbsoluteFill>
 {comic&&<div style={{position:'absolute',top:128,left:64,right:64,color:'#ffca94',fontWeight:800,fontSize:49,letterSpacing:2,textShadow:'0 3px 8px #111'}}>BYTE'S NEW GLASSES</div>}
 {cap&&<div style={{position:'absolute',left:60,right:105,top:1464,textAlign:'center',display:'flex',justifyContent:'center',alignItems:'center',minHeight:122,padding:'10px 24px',boxSizing:'border-box',fontSize:cap[2].length>33?49:55,lineHeight:1.10,fontWeight:850,color:'#fff9f0',WebkitTextStroke:'2.2px #171722',paintOrder:'stroke fill',textShadow:'0 3px 5px #111, 0 0 11px #171722',textWrap:'balance'}}>
 <span style={{background:'rgba(18,23,36,.40)',borderRadius:12,padding:'5px 13px'}}>{cap[2].split(/\b(PDFs?|OCR|pixels|Nothing|nothing|text|source|page|layout)\b/g).map((w,j)=><span key={j} style={{color:j%2?'#ffcd8b':undefined}}>{w}</span>)}</span></div>}
 </AbsoluteFill>
}
registerRoot(()=> <Composition id="PDFVision" component={Film} durationInFrames={3780} fps={FPS} width={W} height={H}/>);
