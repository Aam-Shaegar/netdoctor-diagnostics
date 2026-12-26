use super::*;
use std::ptr::{null, null_mut};
use windows_sys::Win32::Foundation::{ERROR_ACCESS_DENIED, GetLastError, INVALID_HANDLE_VALUE};
use windows_sys::Win32::NetworkManagement::{IpHelper::*, Ndis::IfOperStatusUp, WiFi::*};
use windows_sys::Win32::Networking::WinSock::AF_INET;

fn signal(row: &MIB_IF_ROW2) -> std::result::Result<i16, Missing> {
    let mut handle = null_mut();
    let mut version = 0;
    if unsafe { WlanOpenHandle(2, null(), &mut version, &mut handle) } != 0 {
        return Err(Missing::Unsupported);
    }
    let mut size = 0;
    let mut data = null_mut();
    let status = unsafe {
        WlanQueryInterface(
            handle,
            &row.InterfaceGuid,
            wlan_intf_opcode_rssi,
            null(),
            &mut size,
            &mut data,
            null_mut(),
        )
    };
    let value = if status == 0 && !data.is_null() && size >= 4 {
        let dbm = unsafe { data.cast::<i32>().read_unaligned() };
        (-127..0).contains(&dbm).then_some(dbm as i16)
    } else {
        None
    };
    unsafe {
        if !data.is_null() {
            WlanFreeMemory(data);
        }
        WlanCloseHandle(handle, null());
    }
    value.ok_or(if status == ERROR_ACCESS_DENIED {
        Missing::Denied
    } else {
        Missing::Unsupported
    })
}

pub fn current(radio: bool) -> Option<Route> {
    let mut table = null_mut();
    if unsafe { GetIpForwardTable2(AF_INET, &mut table) } != 0 || table.is_null() {
        return None;
    }
    let rows = unsafe {
        std::slice::from_raw_parts(
            std::ptr::addr_of!((*table).Table).cast::<MIB_IPFORWARD_ROW2>(),
            (*table).NumEntries as usize,
        )
    };
    let winner = rows
        .iter()
        .filter(|r| r.DestinationPrefix.PrefixLength == 0 && !r.Loopback)
        .filter_map(|r| {
            let mut ip = MIB_IPINTERFACE_ROW {
                Family: AF_INET,
                InterfaceIndex: r.InterfaceIndex,
                ..Default::default()
            };
            let mut iface = MIB_IF_ROW2 {
                InterfaceIndex: r.InterfaceIndex,
                ..Default::default()
            };
            if unsafe { GetIpInterfaceEntry(&mut ip) } != 0
                || unsafe { GetIfEntry2(&mut iface) } != 0
                || iface.OperStatus != IfOperStatusUp
            {
                return None;
            }
            Some((r.Metric.saturating_add(ip.Metric), iface, unsafe {
                r.NextHop.Ipv4.sin_addr.S_un.S_addr
            }))
        })
        .min_by_key(|x| x.0);
    unsafe { FreeMibTable(table.cast()) };
    let Some((_, iface, gateway)) = winner else {
        return Some(Route {
            device: String::new(),
            gateway: None,
            medium: Medium::Offline,
            vpn: None,
            radio: Err(Missing::NoRoute),
        });
    };
    let medium = match iface.Type {
        IF_TYPE_ETHERNET_CSMACD => Medium::Ethernet,
        IF_TYPE_IEEE80211 => Medium::Wifi,
        IF_TYPE_WWANPP | IF_TYPE_WWANPP2 => Medium::Mobile,
        _ => Medium::Other,
    };
    Some(Route {
        device: format!("{}-{}", iface.InterfaceIndex, iface.NetworkGuid.data1),
        gateway: Some(Ipv4Addr::from(gateway.to_ne_bytes())),
        medium,
        vpn: Some(matches!(iface.Type, IF_TYPE_TUNNEL | IF_TYPE_PPP)),
        radio: if radio && medium == Medium::Wifi {
            signal(&iface)
        } else {
            Err(Missing::Unsupported)
        },
    })
}

pub fn ping(ip: Ipv4Addr) -> Probe {
    let handle = unsafe { IcmpCreateFile() };
    if handle == INVALID_HANDLE_VALUE {
        return Probe::Absent(Missing::Unsupported);
    }
    let mut buffer = [0u64; 16];
    let request = [0u8; 8];
    let count = unsafe {
        IcmpSendEcho(
            handle,
            u32::from_ne_bytes(ip.octets()),
            request.as_ptr().cast(),
            8,
            null(),
            buffer.as_mut_ptr().cast(),
            size_of_val(&buffer) as u32,
            750,
        )
    };
    let error = unsafe { GetLastError() };
    unsafe { IcmpCloseHandle(handle) };
    let reply = unsafe { buffer.as_ptr().cast::<ICMP_ECHO_REPLY>().read_unaligned() };
    if count > 0 && reply.Status == 0 {
        Probe::Hit(reply.RoundTripTime)
    } else if count > 0 || error == IP_REQ_TIMED_OUT {
        Probe::Timeout
    } else {
        Probe::Absent(Missing::Unsupported)
    }
}
