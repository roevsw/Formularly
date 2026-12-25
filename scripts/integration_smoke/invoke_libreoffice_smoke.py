import sys, time
import uno

def connect(port):
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local)
    last = None
    for _ in range(120):
        try:
            return resolver.resolve("uno:socket,host=127.0.0.1,port=%d;urp;StarOffice.ComponentContext" % port)
        except Exception as exc:
            last = exc
            time.sleep(0.5)
    raise RuntimeError("cannot connect: %s" % last)

port = int(sys.argv[1])
ctx = connect(port)
smgr = ctx.ServiceManager
factory = smgr.createInstanceWithContext(
    "com.sun.star.script.provider.MasterScriptProviderFactory", ctx)
prov = factory.createScriptProvider("")
url = "vnd.sun.star.script:libreoffice_smoke_driver.py$run?language=Python&location=user"
try:
    script = prov.getScript(url)
    res = script.invoke((), (), ())
    print("invoked:", res)
except Exception as exc:
    print("DRIVER ERROR:", repr(exc))
    sys.exit(1)
