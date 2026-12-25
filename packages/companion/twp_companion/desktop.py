"""Minimal desktop launcher; all backend credentials remain in process memory."""
import threading
import webbrowser

from . import api, bridge, demo, model, remote, paper_desktop


def main():
    import tkinter as tk
    from tkinter import ttk, messagebox
    root = tk.Tk()
    root.title("TwoWeeksPhase Companion — Preview")
    root.geometry("560x330")
    root.columnconfigure(0, weight=1)
    frame = ttk.Frame(root, padding=20)
    frame.grid(sticky="nsew")
    frame.columnconfigure(0, weight=1)
    ttk.Label(frame, text="TwoWeeksPhase Companion", font=("TkDefaultFont", 17)).grid(sticky="w")
    ttk.Label(frame, text="Experimental • local read-only dashboard").grid(sticky="w", pady=(0,12))
    ttk.Label(frame, text="Trusted engine API origin").grid(sticky="w")
    origin = ttk.Entry(frame)
    origin.grid(sticky="ew")
    ttk.Label(frame, text="Authorized session token (not stored)").grid(sticky="w", pady=(8,0))
    token = ttk.Entry(frame, show="*")
    token.grid(sticky="ew")
    status = tk.StringVar(value="No session running.")
    server = None
    thread = None

    def stop():
        nonlocal server, thread
        if server is not None:
            server.shutdown()
            server.server_close()
            server = None
            thread = None
        status.set("No session running.")

    def launch(is_demo):
        nonlocal server, thread
        if server is not None:
            messagebox.showinfo("Companion","Stop the current local dashboard first.")
            return
        try:
            client = demo.DemoClient() if is_demo else api.Client(origin.get(), token.get())
            token.delete(0, tk.END)
            server = bridge.BridgeServer(client, demo=is_demo)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            webbrowser.open(server.url)
            status.set("Local dashboard running. Keep its browser URL private.")
        except (OSError, ValueError, model.InvalidData, api.ApiFailure):
            token.delete(0, tk.END)
            if server is not None:
                if thread is not None:
                    server.shutdown()
                server.server_close()
                server = thread = None
            messagebox.showerror("Companion","Could not open the local dashboard.")
    def paper():
        try:
            client=remote.PaperClient(origin.get(),token.get())
            token.delete(0,tk.END)
            paper_desktop.open_manager(root,client)
        except (ValueError,OSError,model.InvalidData):
            token.delete(0,tk.END)
            messagebox.showerror("Companion","A trusted API and authorized session are required.")
    controls = ttk.Frame(frame)
    controls.grid(sticky="w", pady=12)
    ttk.Button(controls,text="Open dashboard",command=lambda:launch(False)).pack(side="left")
    ttk.Button(controls,text="Demo",command=lambda:launch(True)).pack(side="left",padx=6)
    ttk.Button(controls,text="Stop",command=stop).pack(side="left")
    ttk.Button(controls,text="Paper workspaces",command=paper).pack(side="left",padx=6)
    ttk.Label(frame,textvariable=status,wraplength=420).grid(sticky="w")
    def close():
        if any(getattr(w,"operation_active",lambda:False)() for w in root.winfo_children()):
            messagebox.showinfo("Companion","A Paper operation is running. Close it after completion.")
            return
        stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    main()
