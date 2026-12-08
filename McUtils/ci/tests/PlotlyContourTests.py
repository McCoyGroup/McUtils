import unittest
import numpy as np
from McUtils.Plots import ContourPlot


class PlotlyContourTests(unittest.TestCase):
    def test_native_contour_animation_keeps_data_orientation_and_color_limits(self):
        x=np.linspace(-2,2,5);y=np.linspace(-1,1,7)
        z=y[:,None]+x[None,:]**2
        levels=np.linspace(-2,6,17)
        frames=[ContourPlot(x,y,z+offset,backend='plotly',levels=levels,
            plot_label='Hydrogen density',axes_labels=['x','y']) for offset in [0,1]]
        frames[0].animate_frames(frames,frame_labels=['2.4 Å','2.6 Å'])
        figure=frames[0].figure.to_plotly()
        self.assertEqual(figure.layout.title.text,'Hydrogen density')
        self.assertEqual(len(figure.frames),2)
        self.assertGreaterEqual(figure.layout.margin.b,190)
        self.assertLess(figure.layout.sliders[0].y,0)
        self.assertLess(figure.layout.updatemenus[0].y,figure.layout.sliders[0].y)
        height=frames[0].figure.height
        frames[0].animate_frames(frames,frame_labels=['2.4 Å','2.6 Å'])
        self.assertEqual(frames[0].figure.height,height)
        for index,frame in enumerate(figure.frames):
            trace=frame.data[0]
            np.testing.assert_allclose(trace.z,z+index)
            self.assertEqual(trace.zmin,-2)
            self.assertEqual(trace.zmax,6)
            self.assertEqual(trace.contours.size,.5)
            self.assertEqual(trace.contours.coloring,'fill')

    def test_rectilinear_mesh_and_line_contours(self):
        x,y=np.meshgrid(np.arange(5),np.arange(3))
        plot=ContourPlot(x,y,x+y,method='contour',backend='plotly',levels=5)
        trace=plot.figure.to_plotly().data[0]
        np.testing.assert_array_equal(trace.x,np.arange(5))
        np.testing.assert_array_equal(trace.y,np.arange(3))
        self.assertEqual(trace.contours.coloring,'lines')

    def test_nonuniform_levels_are_explicitly_rejected(self):
        with self.assertRaisesRegex(ValueError,'equally spaced'):
            ContourPlot(np.arange(3),np.arange(4),np.zeros((4,3)),
                backend='plotly',levels=[0,1,3])
