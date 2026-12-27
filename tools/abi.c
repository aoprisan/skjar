/* Prints the kernel ABI facts src/abi.blood relies on.
 * cc tools/abi.c -o /tmp/abi && /tmp/abi */
#include <poll.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <termios.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <linux/fb.h>
#include <linux/input.h>
#include <linux/kd.h>
#include <linux/vt.h>
#define N(x) printf("%-28s 0x%08lx\n", #x, (unsigned long)(x))
#define S(t) printf("%-28s %zu bytes\n", #t, sizeof(struct t))
#define O(t, f) printf("  %-26s @%zu size %zu\n", #f, offsetof(struct t, f), sizeof(((struct t *)0)->f))
int main(void) {
  N(DRM_IOCTL_SET_MASTER); N(DRM_IOCTL_DROP_MASTER);
  N(DRM_IOCTL_MODE_GETRESOURCES); N(DRM_IOCTL_MODE_GETCONNECTOR); N(DRM_IOCTL_MODE_GETENCODER);
  N(DRM_IOCTL_MODE_GETCRTC); N(DRM_IOCTL_MODE_SETCRTC); N(DRM_IOCTL_MODE_PAGE_FLIP);
  N(DRM_IOCTL_MODE_CREATE_DUMB); N(DRM_IOCTL_MODE_MAP_DUMB); N(DRM_IOCTL_MODE_DESTROY_DUMB);
  N(DRM_IOCTL_MODE_ADDFB); N(DRM_IOCTL_MODE_RMFB); N(DRM_IOCTL_MODE_DIRTYFB);
  N(FBIOGET_VSCREENINFO); N(FBIOGET_FSCREENINFO); N(FBIOPAN_DISPLAY);
  N(EVIOCGRAB); N(EVIOCGNAME(256)); N(EVIOCGABS(ABS_X)); N(EVIOCGABS(ABS_MT_POSITION_X));
  N(KDGETMODE); N(KDSETMODE); N(KDGKBMODE); N(KDSKBMODE);
  N(VT_GETSTATE); N(VT_ACTIVATE); N(VT_WAITACTIVE); N(VT_SETMODE); N(VT_RELDISP);
  N(KD_GRAPHICS); N(K_OFF); N(POLLIN); N(SYS_pidfd_open);
  N(DRM_MODE_PAGE_FLIP_EVENT); N(DRM_EVENT_FLIP_COMPLETE); N(DRM_MODE_TYPE_PREFERRED);
  N(VT_GETMODE); N(VT_PROCESS); N(VT_ACKACQ);
  N(EVIOCGPROP(96)); N(EVIOCGBIT(EV_KEY, 96)); N(EVIOCGMTSLOTS(260));
  N(INPUT_PROP_POINTER); N(INPUT_PROP_DIRECT); N(BTN_LEFT); N(BTN_TOUCH); N(BTN_TOOL_FINGER);
  N(ABS_MT_SLOT); N(ABS_MT_POSITION_X); N(ABS_MT_POSITION_Y); N(ABS_MT_TRACKING_ID);
  N(TCGETS); N(TCSETS);
  S(drm_mode_card_res); O(drm_mode_card_res, connector_id_ptr); O(drm_mode_card_res, count_fbs); O(drm_mode_card_res, max_height);
  S(drm_mode_modeinfo); O(drm_mode_modeinfo, vrefresh); O(drm_mode_modeinfo, name);
  S(drm_mode_get_connector); O(drm_mode_get_connector, count_modes); O(drm_mode_get_connector, connection);
  N(DRM_IOCTL_MODE_SETPROPERTY); S(drm_mode_connector_set_property); O(drm_mode_connector_set_property, prop_id); N(DRM_MODE_DPMS_OFF); N(FBIOBLANK); N(FB_BLANK_POWERDOWN);
  N(DRM_IOCTL_MODE_GETPROPERTY); S(drm_mode_get_property); O(drm_mode_get_property, name); O(drm_mode_get_property, count_enum_blobs);
  S(drm_mode_get_encoder); S(drm_mode_crtc); O(drm_mode_crtc, mode); S(drm_mode_crtc_page_flip);
  S(drm_mode_create_dumb); O(drm_mode_create_dumb, size); S(drm_mode_map_dumb); S(drm_mode_destroy_dumb);
  S(drm_mode_fb_cmd); S(drm_mode_fb_dirty_cmd); S(drm_event_vblank);
  S(fb_var_screeninfo); S(fb_fix_screeninfo); O(fb_var_screeninfo, bits_per_pixel); O(fb_var_screeninfo, red);
  O(fb_fix_screeninfo, smem_start); O(fb_fix_screeninfo, visual); O(fb_fix_screeninfo, line_length); O(fb_fix_screeninfo, accel);
  S(input_event); O(input_event, type); S(input_absinfo); S(vt_mode); S(vt_stat); S(pollfd);
  return 0;
}
