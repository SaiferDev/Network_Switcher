import wmi
import sys
import json
import os
import ctypes
import time
from tkinter import Tk, Label, Button, Frame, messagebox, OptionMenu, StringVar, Entry, Toplevel, Radiobutton, DISABLED, \
    NORMAL, Text, END
import ipaddress
import re

# --- КОНСТАНТЫ И ФАЙЛ ХРАНЕНИЯ ---
PROFILE_FILE = "network_profiles.json"
WMI_DELAY_SECONDS = 5  # 💡 УВЕЛИЧЕНА задержка для надежного обновления WMI
DEFAULT_PROFILE_NAME = "Новый профиль"

# --- РЕГУЛЯРНЫЕ ВЫРАЖЕНИЯ ДЛЯ ВАЛИДАЦИИ ---
# Простая маска IP V4 (проверяет структуру XXX.XXX.XXX.XXX)
IP_REGEX = r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$"
# CIDR нотация (например, /24)
CIDR_REGEX = r"^\/\d{1,2}$"
# Диапазон для шлюза
GATEWAY_REGEX = IP_REGEX


# ==============================================================================
# 0. ФУНКЦИЯ КОНВЕРТАЦИИ CIDR И ВАЛИДАЦИИ
# ==============================================================================

def validate_ip_format(ip_string):
    """Проверяет базовый формат IP-адреса с помощью RegEx и ipaddress."""
    if not re.match(IP_REGEX, ip_string):
        raise ValueError("Неверная структура (XXX.XXX.XXX.XXX).")
    try:
        ipaddress.IPv4Address(ip_string)
    except ValueError as e:
        raise ValueError(f"Недопустимый адрес: {e}")


def cidr_to_decimal(mask_string):
    """
    Конвертирует CIDR-нотацию (/24) или проверяет десятичную маску.
    Возвращает десятичную маску (255.255.255.0) или возбуждает ошибку.
    """
    mask_string = mask_string.strip()
    if not mask_string:
        return None

    try:
        if re.match(CIDR_REGEX, mask_string):
            # CIDR нотация
            prefix = int(mask_string[1:])
            if 0 <= prefix <= 32:
                # Используем фиктивный IP для создания сетевого объекта и получения маски
                network = ipaddress.ip_network(f'0.0.0.0/{prefix}', strict=False)
                return str(network.netmask)
            else:
                raise ValueError("Неверное значение префикса CIDR (0-32).")
        else:
            # Десятичная нотация. Проверяем формат RegEx и ipaddress
            if not re.match(IP_REGEX, mask_string):
                raise ValueError("Неверная структура десятичной маски (XXX.XXX.XXX.XXX).")
            # Проверка ipaddress на валидность маски
            ipaddress.IPv4Address(mask_string)
            return mask_string

    except ValueError as e:
        raise ValueError(f"Ошибка маски '{mask_string}': {e}")


# ==============================================================================
# I. ФУНКЦИИ WMI И СТАТУСА
# ==============================================================================

def is_admin():
    """Проверка прав администратора. ИСПРАВЛЕНО."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False


def get_adapter_status(adapter):
    """Преобразует WMI NetConnectionStatus в читаемый статус."""
    try:
        status_map = {
            0: "Отключен",
            1: "Подключение",
            2: "Подключен",
            7: "Нет медиа",
        }
        if hasattr(adapter, 'NetConnectionStatus') and adapter.NetConnectionStatus in [2, 4, 5, 6, 9, 10]:
            return "Подключен"
        if hasattr(adapter, 'NetConnectionStatus'):
            return status_map.get(adapter.NetConnectionStatus, "Неизвестно")
        return "Неизвестно"
    except Exception:
        return "Ошибка статуса"


def get_network_adapter_configs():
    """Возвращает список всех сетевых адаптеров с IP-стеком (СВЕЖИЕ ДАННЫЕ WMI)."""
    adapter_list = []
    try:
        c = wmi.WMI()
        all_configs = c.Win32_NetworkAdapterConfiguration(IPEnabled=True)

        for config in all_configs:
            try:
                adapters = config.associators(wmi_result_class='Win32_NetworkAdapter')
                if not config.Description:
                    continue

                status_text = "Неизвестно"
                if adapters:
                    adapter = adapters[0]
                    status_text = get_adapter_status(adapter)

                display_name = f"{config.Description} ({status_text})"
                adapter_list.append((config, display_name))

            except Exception:
                pass

        return adapter_list

    except wmi.x_wmi:
        messagebox.showerror("Ошибка WMI",
                             "Не удалось инициализировать WMI-интерфейс. Убедитесь, что запуск от имени Администратора.")
        return []
    except Exception as e:
        messagebox.showerror("Критическая ошибка", f"Непредвиденная ошибка при чтении WMI: {e}")
        return []


# ==============================================================================
# II. ФУНКЦИИ УПРАВЛЕНИЯ ПРОФИЛЯМИ (JSON)
# ==============================================================================

def load_profiles():
    """Загружает профили из JSON-файла."""
    if not os.path.exists(PROFILE_FILE):
        return {}
    try:
        with open(PROFILE_FILE, 'r') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_profiles(profiles):
    """Сохраняет профили в JSON-файл."""
    try:
        with open(PROFILE_FILE, 'w') as f:
            json.dump(profiles, f, indent=4)
    except Exception as e:
        messagebox.showerror("Ошибка сохранения", f"Не удалось сохранить профили: {e}")


def get_current_config(wmi_config):
    """
    Извлекает и форматирует данные из WMI-объекта в словарь для профиля.
    """
    if not wmi_config:
        return None

    ip_list = wmi_config.IPAddress if wmi_config.IPAddress else []
    subnet_list = wmi_config.IPSubnet if wmi_config.IPSubnet else []
    gateway_list = wmi_config.DefaultIPGateway if wmi_config.DefaultIPGateway else []
    dns_list = wmi_config.DNSServerSearchOrder if wmi_config.DNSServerSearchOrder else []

    # Форматируем IP и Маски в строку для отображения (IP и десятичная маска)
    ip_mask_pairs = [f"{ip} ({mask})" for ip, mask in zip(ip_list, subnet_list)]

    return {
        "ip_type": "dhcp" if wmi_config.DHCPEnabled else "static",
        "ip_mask_display": "\n".join(ip_mask_pairs) if ip_mask_pairs else "N/A",  # Для отображения в GUI
        "ip_addresses": ip_list,  # Для сохранения/применения (десятичный формат)
        "subnet_masks": subnet_list,  # Для сохранения/применения (десятичный формат)
        "gateways": gateway_list,
        "dns_servers": dns_list
    }


def apply_profile_to_wmi(wmi_config, profile):
    """Применяет настройки из профиля к выбранному WMI-объекту."""

    if profile['ip_type'] == 'dhcp':
        ret_ip = wmi_config.EnableDHCP()
        ret_dns = wmi_config.SetDNSServerSearchOrder()

        if ret_ip[0] != 0 or ret_dns[0] != 0:
            messagebox.showerror("Ошибка", f"Не удалось установить DHCP. Коды: IP={ret_ip[0]}, DNS={ret_dns[0]}")
            return False

    elif profile['ip_type'] == 'static':

        ip_addresses = profile['ip_addresses']
        subnet_masks = profile['subnet_masks']  # WMI ожидает десятичный формат
        gateway = profile['gateways']
        dns_servers = profile['dns_servers']

        # 1. Проверяем соответствие количества IP и Масок
        if len(ip_addresses) != len(subnet_masks):
            messagebox.showerror("Ошибка", "Количество IP-адресов должно совпадать с количеством Масок подсети.")
            return False

        # 2. Применяем IP и Маски
        ret_ip = wmi_config.EnableStatic(IPAddress=ip_addresses, SubnetMask=subnet_masks)
        if ret_ip[0] != 0:
            messagebox.showerror("Ошибка", f"Не удалось установить статичные IP/Маски. Код: {ret_ip[0]}")
            return False

        # 3. Применяем шлюз
        ret_gw = wmi_config.SetGateways(DefaultIPGateway=gateway)
        if ret_gw[0] != 0:
            messagebox.showerror("Ошибка", f"Не удалось установить шлюз. Код: {ret_gw[0]}")
            return False

        # 4. Применяем DNS
        ret_dns = wmi_config.SetDNSServerSearchOrder(DNSServerSearchOrder=dns_servers)
        if ret_dns[0] != 0:
            messagebox.showerror("Ошибка", f"Не удалось установить DNS. Код: {ret_dns[0]}")
            return False

    return True


# ==============================================================================
# III. ЛОГИКА ГРАФИЧЕСКОГО ИНТЕРФЕЙСА (Tkinter)
# ==============================================================================

class NetworkManagerApp:
    def __init__(self, master):
        self.master = master
        master.title("Менеджер Сетевых Профилей (WMI)")
        master.resizable(False, False)

        # --- Объявление атрибутов ---
        self.top_create = None
        self.top_save = None
        self.static_fields = {}
        self.adapter_data = []
        self.profiles = {}
        self.current_config_data = {}

        # 1. Проверка прав администратора
        if not is_admin():
            messagebox.showerror("Ошибка Прав", "Приложение должно быть запущено от имени Администратора!")
            master.destroy()
            sys.exit()

        self.profiles = load_profiles()

        # 💡 Инициализация адаптеров и меню
        self.adapter_data = get_network_adapter_configs()
        self.setup_adapter_selection(master)

        # --- Фреймы ---
        self.frame_adapter = Frame(master, padx=10, pady=5)
        self.frame_adapter.pack(fill='x')
        self.frame_current = Frame(master, padx=10, pady=5, bd=2, relief='groove')
        self.frame_current.pack(fill='x', pady=5)
        self.frame_actions = Frame(master, padx=10, pady=5)
        self.frame_actions.pack(fill='x')

        # --- Секция Адаптера ---
        Label(self.frame_adapter, text="Выберите адаптер:", font=('Arial', 10, 'bold')).pack(side='left', padx=5)

        if self.adapter_data:
            adapter_names = [name for cfg, name in self.adapter_data]
            self.adapter_menu = OptionMenu(self.frame_adapter, self.selected_adapter_name, *adapter_names)
            self.adapter_menu.pack(side='left', fill='x', expand=True)
            self.selected_adapter_name.trace_add("write", self.update_current_config_display)

            # Кнопка "Обновить" вызывает принудительное перечитывание WMI
            Button(self.frame_adapter, text="Обновить", command=self.refresh_adapter_menu).pack(side='left', padx=10)
        else:
            Label(self.frame_adapter, text=self.selected_adapter_name.get(), fg='red').pack(side='left')

        # --- Секция Текущих Настроек ---
        Label(self.frame_current, text="ТЕКУЩИЕ НАСТРОЙКИ", font=('Arial', 10, 'bold')).grid(row=0, columnspan=2,
                                                                                             pady=5)

        self.labels = {}
        fields = ["DHCP", "IP-адрес (Маска)", "Шлюз", "DNS"]

        for i, field in enumerate(fields):
            Label(self.frame_current, text=f"{field}:", anchor='w').grid(row=i + 1, column=0, sticky='nw', padx=5)
            self.labels[field] = Label(self.frame_current, text="...", anchor='w', justify='left')
            self.labels[field].grid(row=i + 1, column=1, sticky='w', padx=5)

        # --- Секция Действий ---

        Button(self.frame_actions, text="📋 Копировать текущие (Создать профиль)",
               command=self.copy_and_save_profile).pack(pady=5, fill='x')
        Button(self.frame_actions, text="➕ Создать новый профиль вручную",
               command=self.open_create_profile_dialog).pack(pady=5, fill='x')

        # 3. Выбор, Применение, Редактирование, Удаление Профиля
        frame_apply = Frame(self.frame_actions)
        frame_apply.pack(pady=5, fill='x')

        self.profile_names = list(self.profiles.keys())
        self.selected_profile = StringVar(master)
        if self.profile_names:
            self.selected_profile.set(self.profile_names[0])

        Label(frame_apply, text="Профиль:").pack(side='left', padx=5)
        self.profile_menu = OptionMenu(frame_apply, self.selected_profile,
                                       *self.profile_names if self.profile_names else ["Нет профилей"])
        self.profile_menu.pack(side='left', fill='x', expand=True)

        # Кнопки с цветовыми акцентами
        Button(frame_apply, text="🚀 Применить", command=self.apply_selected_profile,
               bg='green', fg='white', activebackground='#006400', activeforeground='white').pack(side='left', padx=5)

        Button(frame_apply, text="✏️ Редактировать", command=self.edit_selected_profile,
               bg='#FF8C00', fg='white', activebackground='#CC7000', activeforeground='white').pack(side='left', padx=5)

        Button(frame_apply, text="🗑️ Удалить", command=self.delete_selected_profile,
               bg='red', fg='white', activebackground='#8B0000', activeforeground='white').pack(side='left')

        # Инициализация отображения
        if self.adapter_data:
            self.update_current_config_display()

    def setup_adapter_selection(self, master):
        """Настраивает выпадающее меню адаптеров при первом запуске."""
        adapter_names = [name for cfg, name in self.adapter_data]

        self.selected_adapter_name = StringVar(master)
        if adapter_names:
            self.selected_adapter_name.set(adapter_names[0])
        else:
            self.selected_adapter_name.set("Нет адаптеров.")

    def refresh_adapter_menu(self):
        """Перечитывает все адаптеры и обновляет меню и текущие настройки."""

        current_selection = self.selected_adapter_name.get()

        # 💡 Принудительное чтение WMI (обновляет self.adapter_data)
        self.adapter_data = get_network_adapter_configs()
        adapter_names = [name for cfg, name in self.adapter_data]

        # Обновление OptionMenu
        menu = self.adapter_menu['menu']
        menu.delete(0, 'end')

        if adapter_names:
            for name in adapter_names:
                menu.add_command(label=name, command=lambda value=name: self.selected_adapter_name.set(value))

                # Сохраняем предыдущий выбор, если он все еще существует
            if current_selection in adapter_names:
                self.selected_adapter_name.set(current_selection)
            else:
                self.selected_adapter_name.set(adapter_names[0])
        else:
            self.selected_adapter_name.set("Нет адаптеров.")

        self.update_current_config_display()  # Обновляем отображение текущих настроек

    def get_selected_wmi_config(self):
        """Возвращает WMI-объект по выбранному (полному) имени из текущего списка."""
        name = self.selected_adapter_name.get()
        for cfg, display_name in self.adapter_data:
            if display_name == name:
                return cfg
        return None

    def update_current_config_display(self, *args):
        """Считывает настройки и обновляет GUI, используя текущий список adapter_data."""
        wmi_config = self.get_selected_wmi_config()

        if wmi_config:
            self.current_config_data = get_current_config(wmi_config)
            data = self.current_config_data
            dhcp_status = "ВКЛЮЧЕН" if data['ip_type'] == 'dhcp' else "ОТКЛЮЧЕН"

            # 1. DHCP
            self.labels["DHCP"].config(text=dhcp_status, fg='green' if data['ip_type'] == 'dhcp' else 'red')

            # 2. IP/Маска
            self.labels["IP-адрес (Маска)"].config(text=data.get('ip_mask_display', "N/A"))

            # 3. Шлюз
            gateway = data['gateways'][0] if data['gateways'] else "Нет"
            self.labels["Шлюз"].config(text=gateway)

            # 4. DNS
            dns_display = "\n".join(data['dns_servers']) if data['dns_servers'] else "Нет"
            self.labels["DNS"].config(text=dns_display)
        else:
            for label in self.labels.values():
                label.config(text="Ошибка/Нет данных", fg='gray')

    def update_profile_menu(self, new_name=None):
        """Обновляет содержимое выпадающего меню профилей."""

        self.profile_names = list(self.profiles.keys())
        menu = self.profile_menu['menu']
        menu.delete(0, 'end')

        if self.profile_names:
            for name in self.profile_names:
                menu.add_command(label=name, command=lambda value=name: self.selected_profile.set(value))

            if new_name and new_name in self.profile_names:
                self.selected_profile.set(new_name)
            elif self.selected_profile.get() not in self.profile_names:
                self.selected_profile.set(self.profile_names[0])
        else:
            self.selected_profile.set("Нет профилей")

    def save_new_profile(self, new_profile, new_name):
        """Сохраняет профиль в JSON и обновляет меню."""

        if new_name in self.profiles:
            if not messagebox.askyesno("Перезапись", f"Профиль '{new_name}' уже существует. Перезаписать?"):
                return False

        if new_profile['ip_type'] == 'dhcp':
            new_profile = {"ip_type": "dhcp"}

        self.profiles[new_name] = new_profile
        save_profiles(self.profiles)

        self.update_profile_menu(new_name)

        messagebox.showinfo("Сохранение", f"Профиль '{new_name}' успешно сохранен!")
        return True

    def open_create_profile_dialog(self, data=None, original_name=None):
        """Открывает диалог для ручного ввода/редактирования настроек профиля."""

        self.top_create = Toplevel(self.master)
        title = f"Редактировать профиль: {original_name}" if original_name else "Создать Новый Профиль"
        self.top_create.title(title)
        self.top_create.transient(self.master)
        self.top_create.focus_set()

        # --- ИНИЦИАЛИЗАЦИЯ ПЕРЕМЕННЫХ ---
        is_static = data['ip_type'] == 'static' if data and data.get('ip_type') else True
        name_var = StringVar(self.top_create, value=original_name if original_name else DEFAULT_PROFILE_NAME)

        if data and is_static:
            ip_text = "\n".join(data.get('ip_addresses', []))
            # 💡 Показываем десятичную маску, так как она хранится в профиле
            mask_text = "\n".join(data.get('subnet_masks', []))
            gateway_text = data.get('gateways', [""])[0] if data.get('gateways') else ""
            dns_text = "\n".join(data.get('dns_servers', []))
        else:
            ip_text = ""
            mask_text = ""
            gateway_text = ""
            dns_text = ""

        ip_type_var = StringVar(self.top_create, value=data.get('ip_type', "static") if data else "static")

        # --- ФРЕЙМЫ ИНПУТОВ ---
        frame_input = Frame(self.top_create, padx=10, pady=10)
        frame_input.pack(fill='both')

        # 1. Имя профиля
        Label(frame_input, text="Имя профиля:").grid(row=0, column=0, sticky='w')
        Entry(frame_input, textvariable=name_var, width=35).grid(row=0, column=1, padx=5, pady=5)

        # 2. Тип IP
        Label(frame_input, text="Тип IP:").grid(row=1, column=0, sticky='w')
        Radiobutton(frame_input, text="Static", variable=ip_type_var, value="static",
                    command=lambda: self.toggle_static_fields(True)).grid(row=1, column=1, sticky='w')
        Radiobutton(frame_input, text="DHCP", variable=ip_type_var, value="dhcp",
                    command=lambda: self.toggle_static_fields(False)).grid(row=1, column=1, padx=60, sticky='w')

        # 3. IP-адреса (Text Widget)
        Label(frame_input, text="IP-адреса (по одному на строку):", justify='left').grid(row=2, column=0, sticky='nw',
                                                                                         pady=5)
        self.ip_text_widget = Text(frame_input, height=4, width=30)
        self.ip_text_widget.insert(END, ip_text)
        self.ip_text_widget.grid(row=2, column=1, padx=5, pady=5)
        self.static_fields["IP"] = self.ip_text_widget

        # 4. Маски подсети (Text Widget - Поддержка CIDR / Десятичной)
        Label(frame_input, text="Маски (CIDR / Десятичная, по одной на строку):", justify='left').grid(row=3, column=0,
                                                                                                       sticky='nw',
                                                                                                       pady=5)
        self.mask_text_widget = Text(frame_input, height=4, width=30)
        self.mask_text_widget.insert(END, mask_text)
        self.mask_text_widget.grid(row=3, column=1, padx=5, pady=5)
        self.static_fields["Маска"] = self.mask_text_widget

        # 5. Шлюз
        Label(frame_input, text="Шлюз (один адрес):").grid(row=4, column=0, sticky='w')
        self.gateway_var = StringVar(self.top_create, value=gateway_text)
        entry_gw = Entry(frame_input, textvariable=self.gateway_var, width=35)
        entry_gw.grid(row=4, column=1, padx=5, pady=5)
        self.static_fields["Шлюз"] = entry_gw

        # 6. DNS (Text Widget)
        Label(frame_input, text="DNS-серверы (по одному на строку):", justify='left').grid(row=5, column=0, sticky='nw',
                                                                                           pady=5)
        self.dns_text_widget = Text(frame_input, height=4, width=30)
        self.dns_text_widget.insert(END, dns_text)
        self.dns_text_widget.grid(row=5, column=1, padx=5, pady=5)
        self.static_fields["DNS"] = self.dns_text_widget

        # Кнопка сохранения
        Button(self.top_create, text="Сохранить профиль",
               command=lambda: self.process_new_profile_save(name_var, ip_type_var, original_name)).pack(pady=10)

        self.toggle_static_fields(is_static)

    def toggle_static_fields(self, enable):
        """Включает/отключает поля ввода статического IP/DNS в диалоге создания."""
        if enable:
            self.ip_text_widget.config(bg='white', state=NORMAL)
            self.mask_text_widget.config(bg='white', state=NORMAL)
            self.dns_text_widget.config(bg='white', state=NORMAL)
        else:
            self.ip_text_widget.config(bg='light gray', state=DISABLED)
            self.mask_text_widget.config(bg='light gray', state=DISABLED)
            self.dns_text_widget.config(bg='light gray', state=DISABLED)

        self.static_fields["Шлюз"].config(state=NORMAL if enable else DISABLED)

    def process_new_profile_save(self, name_var, ip_type_var, original_name=None):
        """Проверяет данные из диалога создания, конвертирует маски и сохраняет профиль."""

        new_name = name_var.get().strip()

        if not new_name:
            messagebox.showwarning("Ошибка", "Имя профиля не может быть пустым.")
            return

        if original_name and new_name != original_name:
            if original_name in self.profiles:
                del self.profiles[original_name]
            else:
                messagebox.showerror("Ошибка", "Не удалось найти старый профиль для удаления.")
                return

        profile = {"ip_type": ip_type_var.get()}

        if profile['ip_type'] == 'static':

            # --- Парсинг и ВАЛИДАЦИЯ IP-адресов ---
            ip_addresses = [line.strip() for line in self.ip_text_widget.get("1.0", END).strip().split('\n') if
                            line.strip()]

            for ip_addr in ip_addresses:
                try:
                    validate_ip_format(ip_addr)
                except ValueError as e:
                    messagebox.showerror("Ошибка IP-адреса", f"Ошибка в адресе '{ip_addr}': {e}")
                    return

            # --- Парсинг Необработанных Масок (CIDR или Десятичная) ---
            raw_masks = [line.strip() for line in self.mask_text_widget.get("1.0", END).strip().split('\n') if
                         line.strip()]

            if not ip_addresses and not raw_masks:
                messagebox.showwarning("Ошибка", "Необходимо указать IP-адрес(а) и Маску(и) подсети.")
                return

            if len(ip_addresses) != len(raw_masks):
                messagebox.showwarning("Ошибка", "Количество IP-адресов должно совпадать с количеством Масок подсети.")
                return

            # 💡 КОНВЕРТАЦИЯ CIDR В ДЕСЯТИЧНУЮ МАСКУ И ВАЛИДАЦИЯ
            subnet_masks = []
            for raw_mask in raw_masks:
                try:
                    # cidr_to_decimal выполняет обе проверки (CIDR и десятичный формат)
                    decimal_mask = cidr_to_decimal(raw_mask)
                    if decimal_mask:
                        subnet_masks.append(decimal_mask)
                    else:
                        raise ValueError("Пустая маска.")
                except ValueError as e:
                    messagebox.showerror("Ошибка Маски", f"Ошибка конвертации или формата маски '{raw_mask}': {e}")
                    return

            # --- Парсинг и ВАЛИДАЦИЯ Шлюза ---
            gateway = self.gateway_var.get().strip()
            if not gateway:
                messagebox.showwarning("Ошибка", "Необходимо указать Шлюз (один адрес).")
                return

            try:
                validate_ip_format(gateway)
            except ValueError as e:
                messagebox.showerror("Ошибка Шлюза", f"Ошибка в адресе шлюза '{gateway}': {e}")
                return

            profile["gateways"] = [gateway]

            # --- Парсинг и ВАЛИДАЦИЯ DNS ---
            dns_servers = [line.strip() for line in self.dns_text_widget.get("1.0", END).strip().split('\n') if
                           line.strip()]

            for dns_addr in dns_servers:
                try:
                    validate_ip_format(dns_addr)
                except ValueError as e:
                    messagebox.showerror("Ошибка DNS", f"Ошибка в адресе DNS '{dns_addr}': {e}")
                    return

            profile["ip_addresses"] = ip_addresses
            profile["subnet_masks"] = subnet_masks
            profile["dns_servers"] = dns_servers

        if self.save_new_profile(profile, new_name):
            self.top_create.destroy()

    def edit_selected_profile(self):
        """Загружает выбранный профиль и открывает диалог для редактирования."""
        profile_name = self.selected_profile.get()
        if profile_name == "Нет профилей":
            messagebox.showwarning("Внимание", "Выберите профиль для редактирования.")
            return

        profile_data = self.profiles.get(profile_name)
        if profile_data:
            self.open_create_profile_dialog(profile_data, profile_name)

    def copy_and_save_profile(self):
        """Копирует текущие настройки и открывает диалог сохранения."""

        wmi_config = self.get_selected_wmi_config()
        if not wmi_config:
            messagebox.showwarning("Внимание", "Выберите адаптер.")
            return

        profile_to_save = get_current_config(wmi_config)

        if profile_to_save['ip_type'] == 'dhcp':
            if not messagebox.askyesno("Внимание", "Текущий адаптер в режиме DHCP. Скопировать его как профиль DHCP?"):
                return
            profile_to_save = {"ip_type": "dhcp"}

        self.top_save = Toplevel(self.master)
        self.top_save.title("Сохранить Профиль")
        self.top_save.transient(self.master)

        Label(self.top_save, text="Введите имя профиля:").pack(pady=5)
        name_entry = Entry(self.top_save, width=40)
        name_entry.pack(pady=5)

        clean_name = self.selected_adapter_name.get().split(' (')[0]
        name_entry.insert(0, f"Копия {clean_name} ({profile_to_save['ip_type'].upper()})")

        def on_save():
            new_name = name_entry.get().strip()
            if new_name:
                profile_to_save.pop('ip_mask_display', None)

                if self.save_new_profile(profile_to_save, new_name):
                    self.top_save.destroy()
            else:
                messagebox.showwarning("Внимание", "Имя профиля не может быть пустым.")

        Button(self.top_save, text="Сохранить", command=on_save).pack(pady=10)

    def apply_selected_profile(self):
        """Применяет выбранный профиль к текущему адаптеру."""
        profile_name = self.selected_profile.get()
        wmi_config = self.get_selected_wmi_config()

        if not wmi_config:
            messagebox.showwarning("Ошибка", "Адаптер не выбран.");
            return

        profile = self.profiles.get(profile_name)
        if not profile:
            messagebox.showwarning("Ошибка", "Профиль не найден.");
            return

        if messagebox.askyesno("Подтверждение",
                               f"Вы действительно хотите применить профиль '{profile_name}' к адаптеру '{wmi_config.Description}'?"):
            if apply_profile_to_wmi(wmi_config, profile):
                messagebox.showinfo("Успех", f"Профиль '{profile_name}' успешно применен.")

                # Задержка, чтобы настройки успели примениться
                time.sleep(WMI_DELAY_SECONDS)

                # 💡 Вызываем ПЕРЕЧИТЫВАНИЕ WMI, а затем обновление дисплея.
                self.refresh_adapter_menu()

    def delete_selected_profile(self):
        """Удаляет выбранный профиль."""
        profile_name = self.selected_profile.get()
        if profile_name == "Нет профилей":
            messagebox.showwarning("Внимание", "Нечего удалять.");
            return

        if profile_name in self.profiles:
            if messagebox.askyesno("Удаление", f"Вы уверены, что хотите удалить профиль '{profile_name}'?"):
                del self.profiles[profile_name]
                save_profiles(self.profiles)

                self.update_profile_menu()
                messagebox.showinfo("Успех", f"Профиль '{profile_name}' удален.")


# ==============================================================================
# IV. ЗАПУСК ПРИЛОЖЕНИЯ
# ==============================================================================

if __name__ == '__main__':
    root = Tk()
    app = NetworkManagerApp(root)
    root.mainloop()