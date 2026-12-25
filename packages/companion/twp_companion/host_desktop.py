"""Desktop adapter for the existing fenced private-LAN handoff.

All Tk interactions happen on the UI thread; the worker never touches widgets.
The runtime and remote publication still use the same verified CLI primitives.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import threading
import time
import uuid

from . import api, instance, lan, model, revisions, runtime


@dataclass(frozen=True)
class HostRequest:
    store: Path
    stage: Path
    approvals: Path
    whitelist: Path
    geyser: Path | None
    image: str
    address: str
    policy: str
    minutes: int
    share_lan: bool = False

    def execute(self, client, rev, *, stop, ready, review, confirmed=False, backend=None):
        if confirmed is not True:
            raise runtime.RuntimeFailure("Explicit local host review required.")
        if self.policy != rev.policy.digest:
            raise model.InvalidData("Policy approval differs from the selected revision.")
        if type(self.minutes) is not int or not 1 <= self.minutes <= 30:
            raise model.InvalidData("Select a session of 1–30 minutes.")
        options=runtime.Options(self.image,os.getuid() if hasattr(os,"getuid") else 1000,
                                os.getgid() if hasattr(os,"getgid") else 1000)
        network=lan.LanOptions(self.address,play_seconds=self.minutes*60)
        options.validate()
        network.validate()
        store=revisions.Store(self.store,rev.descriptor.world_id)
        if store.get(rev.manifest_id).manifest_id != rev.manifest_id:
            raise model.InvalidData("Local revision differs from selected revision.")
        approvals=instance.load_approvals(self.approvals)
        players=instance.read_json(self.whitelist)
        bridge=instance.read_json(self.geyser) if self.geyser else None
        # The approved local manifest, identities and bridge are validated
        # before any lease request or container startup.
        runtime.verify_stage(store,rev.manifest_id,self.stage,approvals,self.policy)
        lan.whitelist(players)
        lan.bridge_config(rev,bridge,network)
        if stop.is_set():
            raise runtime.RuntimeFailure("Session cancelled before launch.")
        # Independent client: shorter renewal timeouts must not mutate
        # the dashboard client's in-flight requests.
        from .remote import PaperClient
        transfer=PaperClient(client.base,client._token,timeout=5)
        return lan.handoff(transfer,store,rev.manifest_id,self.stage,approvals,
            self.policy,options,network,players,bridge,
            revision_id="rev-"+uuid.uuid4().hex,
            review_after_stop=review,accepted_eula=True,reviewed_image=True,
            reviewed_lan=True,backend=backend,stop=stop,on_ready=ready,share_lan=self.share_lan)


class ReviewGate:
    """One explicit answer from the UI; a timeout always refuses publication."""
    def __init__(self):
        self.event=threading.Event()
        self.lock=threading.Lock()
        self.answer=None

    def respond(self, approved):
        with self.lock:
            if self.answer is not None:
                return False
            self.answer=approved is True
            self.event.set()
            return True

    def wait(self, seconds=300):
        if not self.event.wait(seconds):
            self.respond(False)
        with self.lock:
            return self.answer is True


def open_host(parent, client, rev):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    import queue
    win=tk.Toplevel(parent)
    win.title("Host private LAN — experimental")
    win.geometry("760x620")
    win.columnconfigure(1,weight=1)
    entries={}
    controls=[]
    for i,(key,label,kind) in enumerate((
        ("store","Private revision store","dir"),
        ("stage","Freshly prepared working directory","dir"),
        ("approvals","Reviewed artifact approvals JSON","file"),
        ("whitelist","Verified local player whitelist JSON","file"),
        ("geyser","Reviewed Geyser config JSON (optional)","file"),
        ("image","Reviewed local Java image with digest","text"),
        ("address","Private LAN IPv4 interface","text"),
        ("policy","Reviewed state policy SHA-256","text"),
        ("minutes","Session duration (1–30 minutes)","text"))):
        ttk.Label(win,text=label).grid(row=i,column=0,sticky="w",padx=8,pady=4)
        entry=ttk.Entry(win)
        entry.grid(row=i,column=1,sticky="ew",padx=6)
        entries[key]=entry
        controls.append(entry)
        if kind!="text":
            def browse(e=entry,k=kind):
                result=(filedialog.askdirectory(parent=win) if k=="dir"
                        else filedialog.askopenfilename(parent=win))
                if result:
                    e.delete(0,tk.END)
                    e.insert(0,result)
            button=ttk.Button(win,text="Browse",command=browse)
            button.grid(row=i,column=2,padx=6)
            controls.append(button)
    entries["minutes"].insert(0,"10")
    consent=tk.BooleanVar(value=False)
    check=ttk.Checkbutton(win,variable=consent,text="I reviewed the image, policy, verified identities and LAN, and accept the Minecraft EULA.")
    check.grid(row=9,column=0,columnspan=3,sticky="w",padx=8,pady=8)
    controls.append(check)
    share=tk.BooleanVar(value=False)
    announce=ttk.Checkbutton(win,variable=share,text="Share private LAN address with authorized workspace members while playing.")
    announce.grid(row=10,column=0,columnspan=3,sticky="w",padx=8)
    controls.append(announce)
    status=tk.StringVar(value="Private LAN only. No public game gateway or automatic join.")
    ttk.Label(win,textvariable=status,wraplength=730).grid(row=11,column=0,columnspan=3,sticky="w",padx=8,pady=12)
    events=queue.Queue()
    stop=threading.Event()
    active=False
    gate=None

    def update():
        for widget in controls:
            widget.configure(state="disabled" if active else "normal")
        launch.configure(state="disabled" if active else "normal")
        halt.configure(state="normal" if active else "disabled")

    def start():
        nonlocal active,gate
        if active or not consent.get():
            status.set("Review and explicitly approve the local session first.")
            return
        try:
            values={k:e.get().strip() for k,e in entries.items()}
            if any(not values[k] for k in ("store","stage","approvals","whitelist","image","address","policy","minutes")):
                raise ValueError()
            request=HostRequest(Path(values["store"]),Path(values["stage"]),Path(values["approvals"]),
                Path(values["whitelist"]),Path(values["geyser"]) if values["geyser"] else None,
                values["image"],values["address"],instance.digest(values["policy"]),int(values["minutes"]),share.get())
        except (ValueError,model.InvalidData):
            status.set("Complete all required fields with reviewed local inputs.")
            return
        if not messagebox.askyesno("Host test session","Start the reviewed Paper instance on the selected private LAN? Stop and review the saved state before publishing.",parent=win):
            return
        active=True
        gate=ReviewGate()
        current=gate
        stop.clear()
        update()
        status.set("Verifying local files and acquiring host authority…")
        def review():
            events.put(("review",current))
            return current.wait()
        def worker():
            try:
                result=request.execute(client,rev,stop=stop,
                    ready=lambda:events.put(("ready",None)),review=review,confirmed=True)
                events.put(("done",result))
            except Exception:
                events.put(("failed",None))
        threading.Thread(target=worker,daemon=True).start()

    def poll():
        nonlocal active
        try:
            while True:
                event,value=events.get_nowait()
                if event=="ready":
                    status.set("Paper readiness observed. Friends on the reviewed LAN can join using their verified accounts. Gameplay is not independently verified.")
                elif event=="review":
                    status.set("Server stopped. Review the selected files in the local working directory.")
                    # Nonmodal: the operator can inspect files outside the app.
                    approve.configure(state="normal")
                    reject.configure(state="normal")
                elif event=="done":
                    active=False
                    status.set("Revision published: "+value["manifestId"]+
                        (" — lease released." if value["leaseReleaseConfirmed"] else " — lease release unconfirmed."))
                    approve.configure(state="disabled")
                    reject.configure(state="disabled")
                    update()
                elif event=="failed":
                    active=False
                    status.set("Session stopped or failed. Preserve the working directory; check the runtime marker and remote history before retrying.")
                    approve.configure(state="disabled")
                    reject.configure(state="disabled")
                    update()
        except queue.Empty:
            pass
        win.after(100,poll)

    def answer(value):
        if gate is not None and gate.respond(value):
            status.set("Publishing reviewed state…" if value else "Publication declined.")
        approve.configure(state="disabled")
        reject.configure(state="disabled")

    def stop_session():
        stop.set()
        if gate and approve.instate(["!disabled"]):
            answer(False)
        status.set("Stop requested; waiting for an orderly shutdown.")

    actions=ttk.Frame(win)
    actions.grid(row=12,column=0,columnspan=3,sticky="w",padx=8)
    launch=ttk.Button(actions,text="Host LAN",command=start)
    halt=ttk.Button(actions,text="Stop session",command=stop_session,state="disabled")
    approve=ttk.Button(actions,text="Publish reviewed save",command=lambda:answer(True),state="disabled")
    reject=ttk.Button(actions,text="Keep locally",command=lambda:answer(False),state="disabled")
    for button in (launch,halt,approve,reject):
        button.pack(side="left",padx=3)
    def close():
        if active:
            messagebox.showinfo("Host session","Stop the session and finish or decline publication before closing.",parent=win)
            return
        win.destroy()
    win.operation_active=lambda:active
    win.protocol("WM_DELETE_WINDOW",close)
    poll()
    return win
