/* Parametric particle ribbons rendered only while a monitor is visible. */
(()=>{
let frame, canvas;
function render(t){
 if(!canvas.isConnected)return;
 const g=canvas.getContext('2d'),w=canvas.width,h=canvas.height;
 const moving=canvas.closest('.moving')&&!matchMedia('(prefers-reduced-motion: reduce)').matches;
 const phase=moving?t/1200:0;
 g.clearRect(0,0,w,h);
 g.globalCompositeOperation='lighter';
 for(let j=0;j<36;j++){
   const v=j/35;
   g.fillStyle='hsla('+(185+87*v)+',95%,59%,.76)';
   for(let i=0;i<320;i++){
    const a=i*2*Math.PI/320, b=3*a+phase+v*3.7;
    const r=1+.11*Math.sin(b)+.058*Math.cos(5*a+v*2-phase);
    const x=w/2+Math.cos(a)*r*242;
    const z=Math.cos(b)*40;
    const y=h/2+Math.sin(a)*r*113+z+Math.sin(2*a+phase)*13;
    const size=.8+(z+40)/78;
    g.fillRect(x,y,size*1.55,size*1.55)
   }
 }
 if(moving)frame=requestAnimationFrame(render)
}
function sync(){
 const next=document.querySelector('canvas.orbit');
 if(next===canvas)return;
 cancelAnimationFrame(frame);canvas=next;
 if(canvas)frame=requestAnimationFrame(render);
}
new MutationObserver(sync).observe(document.documentElement,{subtree:true,childList:true});sync();
})();
