import queue
import os
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def find_7zip():
    executable = shutil.which("7z") or shutil.which("7zz")
    if executable:
        return executable
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        directory = os.environ.get(variable)
        if directory:
            candidate = Path(directory) / "7-Zip" / "7z.exe"
            if candidate.is_file():
                return str(candidate)
    return ""


def unpack_image(archive, temporary_directory, seven_zip):
    listing = subprocess.run(
        [str(seven_zip), "l", "-slt", "-ba", "-sccUTF-8", "-p", "--", str(archive)],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
        errors="replace", check=False,
    )
    if listing.returncode:
        raise RuntimeError(f"7-Zip could not list the archive:\n{listing.stderr or listing.stdout}")

    entries = []
    for block in listing.stdout.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, separator, value = line.partition(" = ")
            if separator:
                fields[key] = value
        path = fields.get("Path", "")
        if (path.lower().endswith(".iso")
                and fields.get("Folder") != "+"
                and not fields.get("Attributes", "").startswith("D")):
            entries.append(path)
    if len(entries) != 1:
        raise RuntimeError(f"The archive must contain exactly one ISO file; found {len(entries)}.")

    image = Path(temporary_directory) / "image.iso"
    with image.open("wb") as output:
        result = subprocess.run(
            [str(seven_zip), "e", "-so", "-spd", "-p", "--", str(archive), entries[0]],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.PIPE,
            check=False,
        )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"7-Zip could not unpack the ISO (exit {result.returncode}):\n{detail}")
    return image


class ExtractXisoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Extract XISO")
        self.root.resizable(True, False)
        self.results = queue.Queue()
        self.running = False

        self.image = tk.StringVar()
        self.destination = tk.StringVar()
        self.extractor = tk.StringVar()
        self.seven_zip = tk.StringVar(value=find_7zip())
        self.status = tk.StringVar(value="Ready")

        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        root.columnconfigure(0, weight=1)

        for row, (label, variable, browse) in enumerate((
            ("XISO or 7z file", self.image, self.browse_image),
            ("Output folder", self.destination, self.browse_destination),
            ("Extractor executable", self.extractor, self.browse_extractor),
            ("7-Zip executable (for 7z)", self.seven_zip, self.browse_7zip),
        )):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Entry(frame, textvariable=variable, width=65).grid(
                row=row, column=1, sticky="ew", padx=8
            )
            ttk.Button(frame, text="Browse...", command=browse).grid(row=row, column=2)

        ttk.Label(frame, text="The output folder must not already exist.").grid(
            row=4, column=1, sticky="w"
        )
        self.extract_button = ttk.Button(frame, text="Extract", command=self.start)
        self.extract_button.grid(row=5, column=1, sticky="w", pady=(12, 4))
        ttk.Label(frame, textvariable=self.status).grid(row=6, column=0, columnspan=3, sticky="w")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def browse_image(self):
        path = filedialog.askopenfilename(
            title="Select XISO or 7z archive",
            filetypes=[("ISO images and 7z archives", "*.iso *.7z"), ("All files", "*.*")]
        )
        if path:
            self.image.set(path)

    def browse_destination(self):
        parent = filedialog.askdirectory(title="Select the parent folder for the extracted game")
        if parent:
            image_name = Path(self.image.get().strip().strip('"')).stem
            if image_name.lower().endswith(".xiso"):
                image_name = image_name[:-5]
            self.destination.set(str(Path(parent) / (image_name or "Extracted Game")))

    def browse_extractor(self):
        path = filedialog.askopenfilename(
            title="Select extract-xiso", filetypes=[("Executables", "*.exe"), ("All files", "*.*")]
        )
        if path:
            self.extractor.set(path)

    def browse_7zip(self):
        path = filedialog.askopenfilename(
            title="Select 7-Zip", filetypes=[("Executables", "*.exe"), ("All files", "*.*")]
        )
        if path:
            self.seven_zip.set(path)

    def start(self):
        values = [value.get().strip().strip('"') for value in (
            self.image, self.destination, self.extractor
        )]
        if not all(values):
            messagebox.showerror("Missing path", "Enter all three paths.")
            return

        image, destination, extractor = (Path(value).absolute() for value in values)
        if not image.is_file():
            messagebox.showerror("Invalid input", f"File not found:\n{image}")
            return
        if not extractor.is_file():
            messagebox.showerror("Invalid extractor", f"File not found:\n{extractor}")
            return
        if destination.exists():
            messagebox.showerror("Output exists", f"Choose a new output folder:\n{destination}")
            return
        if not destination.parent.is_dir():
            messagebox.showerror("Invalid output", f"Parent folder not found:\n{destination.parent}")
            return

        seven_zip = None
        if image.suffix.lower() == ".7z":
            seven_zip_path = self.seven_zip.get().strip().strip('"')
            if not seven_zip_path or not Path(seven_zip_path).is_file():
                messagebox.showerror("7-Zip required", "Select the 7-Zip executable to open .7z archives.")
                return
            seven_zip = Path(seven_zip_path).absolute()

        self.running = True
        self.extract_button.config(state="disabled")
        self.status.set("Unpacking archive and extracting... Please wait." if seven_zip
                        else "Extracting... Please wait.")
        threading.Thread(
            target=self.extract, args=(image, destination, extractor, seven_zip), daemon=True
        ).start()
        self.root.after(100, self.check_result)

    def extract(self, image, destination, extractor, seven_zip):
        try:
            if seven_zip:
                with tempfile.TemporaryDirectory(prefix="extract-xiso-", dir=destination.parent) as temp:
                    image = unpack_image(image, temp, seven_zip)
                    self.extract_image(image, destination, extractor)
            else:
                self.extract_image(image, destination, extractor)
        except (OSError, RuntimeError) as error:
            self.results.put((False, str(error)))
            return
        self.results.put((True, f"Extraction complete:\n{destination}"))

    def extract_image(self, image, destination, extractor):
        try:
            destination.mkdir()
        except OSError as error:
            raise RuntimeError(f"Could not create output folder:\n{error}") from error
        try:
            result = subprocess.run(
                [str(extractor), "-q", "-d", str(destination), str(image)],
                capture_output=True, text=True, errors="replace", check=False,
            )
        except OSError as error:
            raise RuntimeError(f"{error}\n\nOutput folder may contain partial files:\n{destination}") from error
        if result.returncode:
            detail = (result.stderr + "\n" + result.stdout).strip()
            raise RuntimeError(
                f"Extractor exited with code {result.returncode}.\n{detail}"
                f"\n\nOutput folder may contain partial files:\n{destination}"
            )

    def check_result(self):
        try:
            success, message = self.results.get_nowait()
        except queue.Empty:
            self.root.after(100, self.check_result)
            return
        self.running = False
        self.extract_button.config(state="normal")
        self.status.set("Extraction complete." if success else "Extraction failed.")
        if success:
            messagebox.showinfo("Extract XISO", message)
        else:
            messagebox.showerror("Extraction failed", message)

    def close(self):
        if self.running:
            messagebox.showwarning("Extraction running", "Wait for extraction to finish before closing.")
        else:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ExtractXisoApp(root)
    root.mainloop()
