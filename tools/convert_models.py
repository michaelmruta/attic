import sys,os,time,numpy as np,torch,coremltools as ct
out=sys.argv[2]
def save(m,ex,name,ref):
    m=m.eval(); tr=torch.jit.trace(m,ex,strict=False,check_trace=False)
    # RangeDim off: batch 1, the ANE likes fixed shapes
    k=ct.convert(tr,inputs=[ct.TensorType(name='x',shape=ex.shape,dtype=np.float32)],outputs=[ct.TensorType(name='y',dtype=np.float32)],minimum_deployment_target=ct.target.macOS13,compute_precision=ct.precision.FLOAT16)
    k.save(out+'/'+name+'.mlpackage'); y=k.predict({'x':ex.numpy()})['y'].ravel(); r=ref(ex.numpy()).ravel()
    print(name,'cosine to original',float((y@r)/np.linalg.norm(y)/np.linalg.norm(r)),y[:3],r[:3]); t=time.time(); [k.predict({'x':ex.numpy()}) for _ in range(50)]; print('ms',(time.time()-t)*20)
if sys.argv[1]=='face':
    import onnx,onnxruntime as ort; from onnx2torch import convert
    p=os.path.expanduser('~/.insightface/models/buffalo_l/w600k_r50.onnx'); s=ort.InferenceSession(p,providers=['CPUExecutionProvider'])
    mo=onnx.load(p); mo.graph.input[0].type.tensor_type.shape.dim[0].dim_value=1
    save(convert(mo),torch.rand(1,3,112,112)*2-1,'Face',lambda x:s.run(None,{s.get_inputs()[0].name:x})[0])
else:
    from transformers import AutoModelForImageClassification
    m=AutoModelForImageClassification.from_pretrained('Falconsai/nsfw_image_detection',attn_implementation='eager'); print(m.config.id2label)
    class W(torch.nn.Module):
        def __init__(s): super().__init__(); s.m=m
        def forward(s,x): return torch.softmax(s.m(pixel_values=x).logits,-1)
    w=W().eval()
    def ref(x):
        with torch.no_grad(): return w(torch.tensor(x)).numpy()
    save(w,torch.rand(1,3,224,224)*2-1,'NSFW',ref)
