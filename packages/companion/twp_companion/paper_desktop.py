"""Desktop Paper workspace manager, with explicit local path selection."""
import json
import queue
import threading
from . import api, artifact_fetch, cache, instance, model, revisions, workspace


def open_manager(root, client):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    win = tk.Toplevel(root)
    win.title("Paper workspaces — experimental")
    win.geometry("920x680")
    win.columnconfigure(0, weight=1)
    win.rowconfigure(2, weight=1)
    header = ttk.Frame(win,padding=10)
    header.grid(row=0,column=0,sticky="ew")
    header.columnconfigure(1,weight=1)
    ttk.Label(header,text="Workspace").grid(row=0,column=0)
    chooser=ttk.Combobox(header,state="readonly")
    chooser.grid(row=0,column=1,sticky="ew",padx=8)
    ttk.Label(header,text="Revision").grid(row=1,column=0)
    revs=ttk.Combobox(header,state="readonly")
    revs.grid(row=1,column=1,sticky="ew",padx=8)
    status=tk.StringVar(value="Connect to a disposable development API.")
    ttk.Label(win,textvariable=status,wraplength=850,padding=8).grid(row=1,column=0,sticky="w")
    body=tk.Text(win,wrap="word",state="disabled")
    body.grid(row=2,column=0,sticky="nsew",padx=10)
    controls=ttk.Frame(win,padding=10)
    controls.grid(row=3,column=0,sticky="ew")
    world_rows=[]
    revision_rows=[]
    selected=None
    busy=False
    alive=True
    events=queue.Queue()
    buttons=[]

    def show(value):
        body.configure(state="normal")
        body.delete("1.0",tk.END)
        body.insert("1.0",json.dumps(value,ensure_ascii=True,indent=2))
        body.configure(state="disabled")

    def sync():
        for button in buttons:
            button.configure(state="disabled" if busy else "normal")
        chooser.configure(state="disabled" if busy else "readonly")
        revs.configure(state="disabled" if busy else "readonly")

    def task(label,work,done):
        nonlocal busy
        if busy:
            return
        busy=True
        status.set(label)
        sync()
        def worker():
            try:
                events.put((done,work(),None))
            except (api.ApiFailure,model.InvalidData,cache.CacheFailure,revisions.RevisionFailure,
                    OSError,ValueError,TypeError,AttributeError,KeyError):
                events.put((None,None,"Operation failed. Check access, reviewed files, local paths and the pilot limits."))
            except Exception:
                events.put((None,None,"Unexpected operation failure; no automatic retry."))
        threading.Thread(target=worker,daemon=True).start()

    def poll():
        nonlocal busy
        if not alive:
            return
        try:
            done,value,error=events.get_nowait()
        except queue.Empty:
            pass
        else:
            busy=False
            sync()
            if error:
                status.set(error)
            else:
                status.set("Operation completed.")
                done(value)
        win.after(100,poll)

    def set_worlds(rows):
        nonlocal world_rows,revision_rows,selected
        world_rows=rows
        revision_rows=[]
        selected=None
        chooser["values"]=[r["name"]+" · "+r["worldId"] for r in rows]
        chooser.set("")
        revs.set("")
        revs["values"]=[]
        show({"workspaces":len(rows),"note":"Select a workspace to inspect revisions."})
        if rows:
            chooser.current(0)
            load_history()

    def refresh():
        task("Loading authorized Paper workspaces…",lambda:workspace.workspaces(client.paper_worlds()),set_worlds)

    def world_id():
        i=chooser.current()
        return world_rows[i]["worldId"] if 0<=i<len(world_rows) else None

    def set_history(rows):
        nonlocal revision_rows,selected
        revision_rows=rows
        selected=None
        revs["values"]=[r["revisionId"]+" · "+r["manifestId"] for r in rows]
        revs.set("")
        show({"publishedRevisions":rows})
        if rows:
            revs.current(0)

    def load_history(*_):
        nonlocal selected,revision_rows
        wid=world_id()
        selected=None
        revision_rows=[]
        revs.set("")
        revs["values"]=[]
        if wid:
            task("Loading published history…",lambda:workspace.history(client.history(wid)),set_history)

    def inspect():
        nonlocal selected
        selected=None
        i=revs.current()
        wid=world_id()
        if not wid or not 0<=i<len(revision_rows):
            status.set("Select a published revision first.")
            return
        mid=revision_rows[i]["manifestId"]
        def done(rev):
            nonlocal selected
            selected=rev
            show(workspace.details(rev))
        task("Reading revision metadata…",lambda:workspace.plan(client,wid,mid),done)

    def create():
        name=simpledialog.askstring("New Paper workspace","Name for a disposable test workspace",parent=win)
        if name and messagebox.askyesno("Create workspace","Create a remote test workspace? This consumes pilot capacity.",parent=win):
            task("Creating workspace…",lambda:client.create(name),lambda _:refresh())

    def reviewed():
        if selected is None:
            status.set("Inspect the revision first.")
            return None
        return simpledialog.askstring("Policy review","Review the displayed policy. Enter its approved SHA-256 digest.",parent=win)

    def pull():
        policy=reviewed()
        if policy is None:
            return
        directory=filedialog.askdirectory(parent=win,title="Select private per-world revision store")
        if directory and messagebox.askyesno("Download","Download the selected reviewed state into the private store? Local HEAD will not change.",parent=win):
            rev=selected
            task("Downloading and verifying…",lambda:workspace.pull(client,directory,rev,policy),show)

    def stage():
        policy=reviewed()
        if policy is None:
            return
        store=filedialog.askdirectory(parent=win,title="Select private revision store")
        if not store:
            return
        local_cache=filedialog.askdirectory(parent=win,title="Select verified artifact cache")
        if not local_cache:
            return
        approvals=filedialog.askopenfilename(parent=win,title="Select local digest approvals JSON")
        if not approvals:
            return
        target=filedialog.asksaveasfilename(parent=win,title="Choose a new working directory name")
        if target and messagebox.askyesno("Stage","Prepare a new directory without launching or overwriting anything?",parent=win):
            rev=selected
            task("Preparing verified working copy…",lambda:workspace.prepare(store,rev,local_cache,approvals,target,policy),show)

    def compare():
        wid=world_id()
        i=revs.current()
        if not wid or not 0<=i<len(revision_rows):
            status.set("Select a published revision.")
            return
        row=revision_rows[i]
        parent=row["parentManifest"]
        if not parent:
            status.set("The initial revision has no parent to compare.")
            return
        task("Comparing selected revision and its parent…",
             lambda:workspace.compare(workspace.plan(client,wid,parent),
                                      workspace.plan(client,wid,row["manifestId"])),show)

    def join():
        wid=world_id()
        if not wid:
            return
        def display(result):
            show(result)
            if result["lan"] is None:
                status.set("No current private LAN announcement. Refresh manually; Internet play is not supported.")
                return
            endpoint=result["lan"]["endpoint"]
            java=endpoint["address"]+":"+str(endpoint["javaPort"])
            bedrock=endpoint["bedrockPort"]
            message="Same private LAN only. Use Minecraft's multiplayer server entry with Java address: "+java
            if bedrock is not None:
                message+=". Bedrock address: "+endpoint["address"]+", port "+str(bedrock)+". Bridge compatibility and account access are not verified."
            message+=". Confirm the address with your host. This hint expires; it is not a public route."
            status.set(message)
        task("Checking current host LAN announcement…",lambda:workspace.lan_status(client,wid),display)

    def usage():
        wid=world_id()
        if wid:
            task("Reading private storage usage…",lambda:client.usage(wid),show)

    def initial():
        wid=world_id()
        if not wid:
            return
        descriptor=filedialog.askopenfilename(parent=win,title="Select reviewed initial instance descriptor JSON")
        if not descriptor:
            return
        policy_file=filedialog.askopenfilename(parent=win,title="Select reviewed portable state policy JSON")
        if not policy_file:
            return
        policy=simpledialog.askstring("Policy review","Enter the independently reviewed policy SHA-256 digest.",parent=win)
        if not policy:
            return
        store=filedialog.askdirectory(parent=win,title="Select empty private per-world store")
        if not store:
            return
        working=filedialog.askdirectory(parent=win,title="Select stopped disposable Paper instance")
        if working and messagebox.askyesno("Publish initial revision","Confirm that the server is stopped and all selected state is reviewed and approved for transfer. Publish to the selected empty test workspace?",parent=win):
            task("Capturing and publishing initial revision…",
                 lambda:workspace.import_initial(client,wid,store,working,descriptor,policy_file,policy,confirmed=True),show)

    def fetch_artifacts():
        if selected is None:
            status.set("Inspect the revision and its pinned artifacts first.")
            return
        local_cache=filedialog.askdirectory(parent=win,title="Select private artifact cache")
        if not local_cache:
            return
        approvals=filedialog.askopenfilename(parent=win,title="Select reviewed artifact approvals JSON")
        if not approvals:
            return
        sources=filedialog.askopenfilename(parent=win,title="Select exact reviewed HTTPS sources JSON")
        if sources and messagebox.askyesno("Fetch artifacts","Download only explicitly approved pinned artifacts? No executable will be launched.",parent=win):
            desc=selected.descriptor
            task("Downloading approved artifacts…",lambda:artifact_fetch.fetch(desc,cache.Cache(local_cache),
                 instance.load_approvals(approvals),instance.read_json(sources),confirmed=True),show)

    def host():
        if selected is None:
            status.set("Inspect the published revision and prepare a fresh working copy first.")
            return
        from . import host_desktop
        host_desktop.open_host(win,client,selected)

    def clear_selection(*_):
        nonlocal selected
        selected=None
        show({"note":"Inspect the newly selected revision before any local operation."})

    chooser.bind("<<ComboboxSelected>>",load_history)
    revs.bind("<<ComboboxSelected>>",clear_selection)
    for index,(label,callback) in enumerate((("Refresh",refresh),("Create workspace",create),("Inspect revision",inspect),
                           ("Download state",pull),("Prepare instance",stage),("Host LAN",host),
                           ("Initial import",initial),("Fetch JARs",fetch_artifacts),("Compare parent",compare),("Storage",usage),("Join LAN",join))):
        button=ttk.Button(controls,text=label,command=callback)
        button.grid(row=index//5,column=index%5,sticky="w",padx=3,pady=3)
        buttons.append(button)

    def close():
        nonlocal alive
        if busy or any(getattr(w,"operation_active",lambda:False)() for w in win.winfo_children()):
            messagebox.showinfo("Companion","An operation is running. Close after it completes.",parent=win)
            return
        alive=False
        win.destroy()
    win.protocol("WM_DELETE_WINDOW",close)
    win.operation_active=lambda:busy or any(getattr(w,"operation_active",lambda:False)() for w in win.winfo_children())
    poll()
    refresh()
    return win
